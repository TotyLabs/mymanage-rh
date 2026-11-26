"""Modelos Laborales API: TLG-INT-001 vertical slice."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import unicodedata
import uuid
from datetime import timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

import config
from payroll_core import audit, compute_file_sha256, get_db, logger, require_admin, safe_join_under_storage, safe_transaction, utc_now
from services.encryption_service import get_encryption_service
from services.signature_file_service import (
    encrypt_signed_pdf_result,
    persist_signed_pdf_encryption_metadata,
)
from services.email_service import EmailService
from services.labor_model_service import ROOT, catalog, get_model, pending_fields, render_instance, resolve_fields

router = APIRouter(prefix="/api/labor-models", tags=["labor-models"])
RESTRICTED_TEMPLATE_CODE = "TLG-INT-001"
MODEL_SUPPORT_URL = "/ui/#/soporte"


class CreateLaborDocumentRequest(BaseModel):
    template_code: str = "TLG-INT-001"
    employee_id: Optional[str] = None


class UpdateLaborDocumentRequest(BaseModel):
    fields: Dict[str, Any] = Field(default_factory=dict)


class EmailLaborDocumentRequest(BaseModel):
    employee_id: Optional[str] = None
    recipient_email: Optional[EmailStr] = None


def _serialize(row) -> dict:
    fields = row["fields"] or {}
    return {
        "id": str(row["id"]),
        "template_code": row["template_code"],
        "template_version": row["template_version"],
        "category": row["category"],
        "title": row["title"],
        "status": row["status"],
        "employee_id": str(row["employee_id"]) if row["employee_id"] else None,
        "fields": fields,
        "pending_fields": pending_fields(fields, row["template_code"]),
        "rendered_pdf_path": row["rendered_pdf_path"],
        "final_pdf_path": row["final_pdf_path"],
        "rendered_pdf_sha256": row["rendered_pdf_sha256"],
        "final_pdf_sha256": row["final_pdf_sha256"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "signed_at": row["signed_at"].isoformat() if row["signed_at"] else None,
    }


def _get_document(db: Session, document_id: str, organization_id: str, for_update: bool = False):
    lock_clause = "FOR UPDATE" if for_update else ""
    row = db.execute(text("""
        SELECT * FROM labor_model_documents
        WHERE id = :id AND organization_id = :org
        """ + lock_clause
    ), {"id": document_id, "org": organization_id}).mappings().first()
    if not row:
        raise HTTPException(404, "labor_document_not_found")
    _ensure_document_model_access(db, organization_id, row["template_code"])
    return row


def _verified_labor_pdf(
    row,
    relative: str,
    db: Optional[Session] = None,
    organization_id: Optional[str] = None,
    actor_id: Optional[str] = None,
) -> tuple[Path, Optional[Path]]:
    path = Path(safe_join_under_storage(relative))
    if not path.is_file():
        raise HTTPException(404, "labor_document_file_missing")

    expected_hash = (
        row["final_pdf_sha256"]
        if relative == row["final_pdf_path"]
        else row["rendered_pdf_sha256"]
    )
    if not expected_hash:
        raise HTTPException(409, "labor_document_integrity_hash_missing")
    temp_path = None
    if db is not None and organization_id:
        encryption_service = get_encryption_service()
        metadata = encryption_service.get_metadata_for_path(db, path, organization_id)
        if metadata:
            expected_purpose = (
                "labor_model_signed_pdf"
                if relative == row["final_pdf_path"]
                else "labor_model_rendered_pdf"
            )
            if metadata.get("purpose") != expected_purpose:
                raise HTTPException(500, "labor_document_encryption_purpose_invalid")
            try:
                temp_path = encryption_service.decrypt_file_to_temp(
                    db,
                    path,
                    organization_id=organization_id,
                    actor_id=actor_id,
                    actor_type="admin",
                    purpose=expected_purpose,
                    expected_plaintext_sha256=expected_hash,
                    suffix=".pdf",
                )
                path = temp_path
            except Exception as exc:
                logger.exception("labor_document.decrypt_failed document_id=%s", row["id"])
                raise HTTPException(500, "labor_document_decryption_failed") from exc
        elif config.APP_ENCRYPTION_ENABLED:
            logger.warning(
                "labor_document.legacy_plaintext_access document_id=%s path=%s",
                row["id"],
                relative,
            )
    try:
        actual_hash = compute_file_sha256(path)
        if hmac.compare_digest(actual_hash, expected_hash):
            return path, temp_path
    except Exception:
        if temp_path:
            temp_path.unlink(missing_ok=True)
        raise
    if temp_path:
        temp_path.unlink(missing_ok=True)
    logger.error("labor_document.integrity_check_failed document_id=%s", row["id"])
    raise HTTPException(500, "labor_document_integrity_check_failed")


def _fields_digest(fields: dict) -> str:
    serialized = json.dumps(fields, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _restricted_company_names() -> set[str]:
    raw_names = os.getenv("RESTRICTED_COMPANY_NAMES", "")
    return {_normalize_company_name(name) for name in raw_names.split(",") if name.strip()}


def _normalize_company_name(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(name))
    return "".join(char.casefold() for char in normalized if char.isalnum())


def _company_has_limited_model_access(user: dict) -> bool:
    organization_name = _normalize_company_name(user.get("organization_name") or "")
    return bool(organization_name and organization_name in _restricted_company_names())


def _ensure_model_access(user: dict, template_code: str) -> None:
    if _company_has_limited_model_access(user) and template_code != RESTRICTED_TEMPLATE_CODE:
        raise HTTPException(403, {
            "code": "labor_model_access_restricted",
            "message": "Para solicitar acceso a todos los modelos debe contactar al administrador.",
            "support_url": MODEL_SUPPORT_URL,
        })


def _ensure_document_model_access(db: Session, organization_id: str, template_code: str) -> None:
    organization_name = db.execute(
        text("SELECT name FROM organizations WHERE id = :org"),
        {"org": organization_id},
    ).scalar()
    _ensure_model_access({"organization_name": organization_name}, template_code)


@router.get("/catalog")
async def get_catalog(user=Depends(require_admin)):
    restricted = _company_has_limited_model_access(user)
    models = catalog()
    if restricted:
        models = [model for model in models if model["code"] == RESTRICTED_TEMPLATE_CODE]
    return {
        "models": models,
        "access_restricted": restricted,
        "support_url": MODEL_SUPPORT_URL,
        "access_message": "Para solicitar acceso a todos los modelos debe contactar al administrador." if restricted else None,
    }


@router.get("/catalog/{template_code}/download")
async def download_labor_template(template_code: str, user=Depends(require_admin)):
    _ensure_model_access(user, template_code)
    try:
        model = get_model(template_code)
    except ValueError as exc:
        raise HTTPException(404, "labor_template_not_found") from exc

    root = ROOT.resolve()
    template_path = (root / model["template_path"]).resolve()
    try:
        template_path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(404, "labor_template_not_found") from exc
    if not template_path.is_file():
        raise HTTPException(404, "labor_template_file_missing")

    return FileResponse(
        str(template_path),
        media_type="application/pdf",
        filename=template_path.name,
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/documents")
async def list_labor_documents(user=Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT * FROM labor_model_documents
        WHERE organization_id = :org AND status <> 'ELIMINADO'
          AND (:restricted = false OR template_code = :allowed_code)
        ORDER BY created_at DESC
    """), {
        "org": user["organization_id"],
        "restricted": _company_has_limited_model_access(user),
        "allowed_code": RESTRICTED_TEMPLATE_CODE,
    }).mappings().all()
    return {"documents": [_serialize(row) for row in rows]}


@router.post("/documents")
async def create_labor_document(
    body: CreateLaborDocumentRequest,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    _ensure_model_access(user, body.template_code)
    model = get_model(body.template_code)
    fields = resolve_fields(db, str(user["organization_id"]), body.employee_id, body.template_code)
    document_id = str(uuid.uuid4())
    db.execute(text("""
        INSERT INTO labor_model_documents (
            id, organization_id, template_code, template_version, category, title,
            status, employee_id, fields, template_path, created_by_user_id
        ) VALUES (
            :id, :org, :code, :version, :category, :title,
            'BORRADOR', :employee, CAST(:fields AS jsonb), :template, :user
        )
    """), {
        "id": document_id,
        "org": user["organization_id"],
        "code": model["code"],
        "version": model["version"],
        "category": model["category"],
        "title": model["title"],
        "employee": body.employee_id,
        "fields": json.dumps(fields),
        "template": model["template_path"],
        "user": user["id"],
    })
    db.commit()
    audit(db, user["organization_id"], "admin", user["id"], "LABOR_MODEL_CREATED", document_id, {"template_code": model["code"]})
    row = _get_document(db, document_id, str(user["organization_id"]))
    return _serialize(row)


@router.get("/documents/{document_id}")
async def get_labor_document(document_id: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    return _serialize(_get_document(db, document_id, str(user["organization_id"])))


@router.patch("/documents/{document_id}")
async def update_labor_document(
    document_id: str,
    body: UpdateLaborDocumentRequest,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    with safe_transaction(db):
        row = _get_document(db, document_id, str(user["organization_id"]), for_update=True)
        if row["status"] in ("FIRMADO", "ENVIADO"):
            raise HTTPException(409, "labor_document_locked")
        previous_fields = dict(row["fields"] or {})
        fields = dict(previous_fields)
        fields.update({key: str(value) if value is not None else "" for key, value in body.fields.items()})
        db.execute(text("""
            UPDATE labor_model_documents
            SET fields = CAST(:fields AS jsonb),
                rendered_pdf_path = NULL,
                rendered_pdf_sha256 = NULL,
                final_pdf_path = NULL,
                final_pdf_sha256 = NULL,
                status = 'BORRADOR',
                updated_at = :now
            WHERE id = :id AND organization_id = :org
        """), {"fields": json.dumps(fields), "now": utc_now(), "id": document_id, "org": user["organization_id"]})
        audit(
            db, user["organization_id"], "admin", user["id"],
            "LABOR_MODEL_FIELDS_UPDATED", document_id,
            {
                "changed_fields": sorted(body.fields),
                "before_sha256": _fields_digest(previous_fields),
                "after_sha256": _fields_digest(fields),
            },
        )
    return _serialize(_get_document(db, document_id, str(user["organization_id"])))


@router.delete("/documents/{document_id}")
async def delete_labor_document(document_id: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    with safe_transaction(db):
        row = _get_document(db, document_id, str(user["organization_id"]), for_update=True)
        if row["status"] == "ELIMINADO":
            raise HTTPException(404, "labor_document_not_found")
        db.execute(text("""
            UPDATE labor_model_documents
            SET status = 'ELIMINADO', updated_at = :now
            WHERE id = :id AND organization_id = :org
        """), {"now": utc_now(), "id": document_id, "org": user["organization_id"]})
        audit(
            db, user["organization_id"], "admin", user["id"],
            "LABOR_MODEL_DELETED", document_id,
            {"fields_sha256": _fields_digest(dict(row["fields"] or {}))},
        )
    return {"status": "deleted", "document": _serialize(_get_document(db, document_id, str(user["organization_id"])))}


@router.post("/documents/{document_id}/autofill")
async def autofill_labor_document(document_id: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    with safe_transaction(db):
        row = _get_document(db, document_id, str(user["organization_id"]), for_update=True)
        if not row["employee_id"]:
            raise HTTPException(400, "employee_required_for_autofill")
        if row["status"] in ("FIRMADO", "ENVIADO"):
            raise HTTPException(409, "labor_document_locked")
        previous_fields = dict(row["fields"] or {})
        fields = resolve_fields(db, str(user["organization_id"]), str(row["employee_id"]), str(row["template_code"]))
        db.execute(text("""
            UPDATE labor_model_documents
            SET fields = CAST(:fields AS jsonb),
                rendered_pdf_path = NULL,
                rendered_pdf_sha256 = NULL,
                final_pdf_path = NULL,
                final_pdf_sha256 = NULL,
                status = 'BORRADOR',
                updated_at = :now
            WHERE id = :id AND organization_id = :org
        """), {"fields": json.dumps(fields), "now": utc_now(), "id": document_id, "org": user["organization_id"]})
        audit(
            db, user["organization_id"], "admin", user["id"],
            "LABOR_MODEL_AUTOFILLED", document_id,
            {
                "before_sha256": _fields_digest(previous_fields),
                "after_sha256": _fields_digest(fields),
            },
        )
    return _serialize(_get_document(db, document_id, str(user["organization_id"])))


@router.post("/documents/{document_id}/render")
async def render_labor_document(document_id: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    row = _get_document(db, document_id, str(user["organization_id"]), for_update=True)
    missing = pending_fields(row["fields"] or {}, row["template_code"])
    if missing:
        raise HTTPException(400, {"code": "required_fields_pending", "fields": missing})
    result = render_instance(
        db, document_id, str(user["organization_id"]), str(user["id"])
    )
    audit(db, user["organization_id"], "admin", user["id"], "LABOR_MODEL_RENDERED", document_id, {"sha256": result["sha256"]})
    return {"status": "rendered", "document": _serialize(_get_document(db, document_id, str(user["organization_id"]))) }


@router.get("/documents/{document_id}/download")
async def download_labor_document(document_id: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    row = _get_document(db, document_id, str(user["organization_id"]))
    relative = row["final_pdf_path"] or row["rendered_pdf_path"]
    if not relative:
        raise HTTPException(404, "labor_document_not_rendered")
    path, temp_path = _verified_labor_pdf(
        row, relative, db, str(user["organization_id"]), str(user["id"])
    )
    return FileResponse(
        str(path),
        media_type="application/pdf",
        filename=f"{row['template_code']}_{document_id[:8]}.pdf",
        headers={"Cache-Control": "private, no-store"},
        background=BackgroundTask(temp_path.unlink, missing_ok=True) if temp_path else None,
    )


@router.post("/documents/{document_id}/sign")
async def sign_labor_document(document_id: str, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    row = db.execute(text("""
        SELECT * FROM labor_model_documents
        WHERE id = :id AND organization_id = :org
        FOR UPDATE
    """), {"id": document_id, "org": user["organization_id"]}).mappings().first()
    if not row:
        raise HTTPException(404, "labor_document_not_found")
    if row["status"] != "LISTO_PARA_FIRMAR":
        raise HTTPException(409, "labor_document_not_ready_for_signature")
    _ensure_document_model_access(db, str(user["organization_id"]), row["template_code"])
    missing = pending_fields(row["fields"] or {}, row["template_code"])
    if missing:
        raise HTTPException(400, {"code": "required_fields_pending", "fields": missing})
    relative = row["rendered_pdf_path"]
    if not relative:
        raise HTTPException(400, "labor_document_must_be_rendered")
    signer = db.execute(text("""
        SELECT id, name, position, signature_image_path, signature_image_data
        FROM company_signers
        WHERE organization_id = :org AND is_active = true
        ORDER BY created_at DESC LIMIT 1
    """), {"org": user["organization_id"]}).mappings().first()
    if not signer:
        raise HTTPException(400, "company_signer_required")
    image_bytes = signer["signature_image_data"]
    if not image_bytes and signer["signature_image_path"] and Path(signer["signature_image_path"]).exists():
        image_bytes = Path(signer["signature_image_path"]).read_bytes()
    if not image_bytes:
        raise HTTPException(400, "company_signer_signature_missing")

    from modules.digital_signature import DigitalSignatureEngine, _pdf_executor
    company_cuit = db.execute(
        text("SELECT cuit FROM organizations WHERE id = :id"),
        {"id": user["organization_id"]},
    ).scalar() or ""
    ctx = {
        "receipt_id": document_id,
        "organization_id": str(user["organization_id"]),
        "receipt_pdf_path": relative,
        "receipt_pdf_sha256": row["rendered_pdf_sha256"],
        "role": "employer",
        "source": "labor_model",
        "doc_type": "labor_model",
        "full_name": signer["name"],
        "cuit": company_cuit,
        "user": {
            "id": user["id"],
            "role": "employer",
            "full_name": signer["name"],
            "dni": company_cuit,
            "email": user.get("email"),
            "organization_id": str(user["organization_id"]),
        },
        "verification_id": f"LM-{document_id}",
    }
    loop = asyncio.get_running_loop()
    source_pdf, source_temp = _verified_labor_pdf(
        row, relative, db, str(user["organization_id"]), str(user["id"])
    )
    if source_temp:
        ctx["_decrypted_pdf_path"] = str(source_pdf)
    try:
        result = await loop.run_in_executor(
            _pdf_executor, DigitalSignatureEngine.process_pdf, ctx, image_bytes
        )
    finally:
        if source_temp:
            source_temp.unlink(missing_ok=True)

    final_relative = result["signed_pdf_relative"]
    signed_hash = result["new_pdf_sha256"]
    encrypt_signed_pdf_result(
        db,
        result,
        organization_id=str(user["organization_id"]),
        actor_id=str(user["id"]),
        actor_type="admin",
        signed_pdf_purpose="labor_model_signed_pdf",
    )
    try:
        with safe_transaction(db):
            db.execute(text("""
                UPDATE labor_model_documents
                SET final_pdf_path = :path, final_pdf_sha256 = :hash, status = 'FIRMADO',
                    signed_by_user_id = :user, signed_at = :now, updated_at = :now
                WHERE id = :id AND organization_id = :org AND status = 'LISTO_PARA_FIRMAR'
            """), {"path": final_relative, "hash": signed_hash, "user": user["id"], "now": utc_now(), "id": document_id, "org": user["organization_id"]})
            persist_signed_pdf_encryption_metadata(
                db, result, actor_id=str(user["id"]), actor_type="admin"
            )
    except Exception:
        for path_key in ("signed_pdf_path", "sig_image_path"):
            artifact_path = result.get(path_key)
            if artifact_path:
                Path(artifact_path).unlink(missing_ok=True)
        raise
    audit(db, user["organization_id"], "admin", user["id"], "LABOR_MODEL_SIGNED", document_id, {"signer_id": str(signer["id"]), "pdf_sha256": signed_hash})
    return {"status": "signed", "document": _serialize(_get_document(db, document_id, str(user["organization_id"]))) }


@router.post("/documents/{document_id}/email")
async def email_labor_document(document_id: str, body: EmailLaborDocumentRequest, user=Depends(require_admin), db: Session = Depends(get_db)):
    row = _get_document(db, document_id, str(user["organization_id"]))
    relative = row["final_pdf_path"] or row["rendered_pdf_path"]
    if not relative:
        raise HTTPException(400, "labor_document_must_be_rendered")

    if bool(body.employee_id) == bool(body.recipient_email):
        raise HTTPException(400, "select_exactly_one_recipient")

    if body.employee_id:
        employee = db.execute(text("""
            SELECT email FROM employees
            WHERE id = :employee AND organization_id = :org AND is_deleted = false
        """), {"employee": body.employee_id, "org": user["organization_id"]}).mappings().first()
        if not employee:
            raise HTTPException(404, "employee_not_found")
        if not employee["email"]:
            raise HTTPException(400, "employee_email_not_configured")
        recipient = employee["email"]
    else:
        recipient = str(body.recipient_email)

    pdf_path, temp_path = _verified_labor_pdf(
        row, relative, db, str(user["organization_id"]), str(user["id"])
    )

    try:
        try:
            await EmailService().send_html(
                to=recipient,
                subject=row["title"] or "Documento laboral",
                body_html="<p>Se adjunta el documento laboral generado por MyManageRH.</p>",
                attachments=[{
                    "filename": f"{row['template_code']}_{document_id[:8]}.pdf",
                    "content": pdf_path.read_bytes(),
                    "subtype": "pdf",
                }],
            )
        except Exception as exc:
            db.execute(text("""
                INSERT INTO labor_model_email_events (labor_document_id, organization_id, recipient_email, status, error)
                VALUES (:doc, :org, :email, 'failed', :error)
            """), {"doc": document_id, "org": user["organization_id"], "email": recipient, "error": str(exc)[:1000]})
            db.commit()
            raise HTTPException(502, "labor_document_email_failed") from exc
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)

    db.execute(text("""
        INSERT INTO labor_model_email_events (labor_document_id, organization_id, recipient_email, status)
        VALUES (:doc, :org, :email, 'sent')
    """), {"doc": document_id, "org": user["organization_id"], "email": recipient})
    db.commit()
    audit(db, user["organization_id"], "admin", user["id"], "LABOR_MODEL_EMAILED", document_id, {"recipient_email": recipient})
    return {"status": "sent", "recipient_email": recipient}