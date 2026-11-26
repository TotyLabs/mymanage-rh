"""
api/pki.py

PKI Endpoints - Serves CRL, Root CA certificate, and OCSP responses.
These endpoints are referenced by CRLDistributionPoints and
AuthorityInfoAccess extensions in the signer certificate.
"""

from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import config
from payroll_core import get_db, logger, require_auth
from services.pki_service import (
    CertificateAlreadyRevoked,
    InvalidRevocationCertificate,
    PKIConfigurationError,
    ensure_crl_current,
    generate_crl,
    revoke_certificate,
)

router = APIRouter(prefix="/pki", tags=["PKI"])

RevocationReason = Literal[
    "unspecified",
    "key_compromise",
    "ca_compromise",
    "affiliation_changed",
    "superseded",
    "cessation_of_operation",
    "certificate_hold",
    "privilege_withdrawn",
    "aa_compromise",
]


class RevokeCertificateRequest(BaseModel):
    certificate_pem: str = Field(..., min_length=64, max_length=65536)
    reason: RevocationReason = "unspecified"


@router.get("/root_ca.crl")
async def get_crl(db: Session = Depends(get_db)):
    """Serve the current CRL in DER format."""
    crl_path = Path(config.X509_CRL_PATH)
    try:
        ensure_crl_current(db)
        crl_data = crl_path.read_bytes()
    except (OSError, PKIConfigurationError, SQLAlchemyError) as exc:
        logger.exception("pki.crl_unavailable")
        raise HTTPException(503, "pki_crl_unavailable") from exc
    return Response(
        content=crl_data,
        media_type="application/pkix-crl",
        headers={"Cache-Control": "public, max-age=300"}
    )


@router.post("/revocations", status_code=201)
async def create_revocation(
    body: RevokeCertificateRequest,
    user=Depends(require_auth),
    db: Session = Depends(get_db),
):
    """Revoke a CA-issued end-entity certificate and publish an updated CRL."""
    operator_ids = config.PKI_REVOCATION_OPERATOR_USER_IDS
    if not operator_ids:
        raise HTTPException(503, "pki_revocation_operator_not_configured")
    if str(user.get("id", "")).lower() not in operator_ids:
        raise HTTPException(403, "pki_revocation_forbidden")

    try:
        revocation = revoke_certificate(
            db,
            body.certificate_pem,
            actor_id=str(user["id"]),
            reason=body.reason,
        )
    except CertificateAlreadyRevoked as exc:
        raise HTTPException(409, "certificate_already_revoked") from exc
    except InvalidRevocationCertificate as exc:
        raise HTTPException(422, str(exc)) from exc
    except PKIConfigurationError as exc:
        logger.exception("pki.revocation_ca_unavailable")
        raise HTTPException(503, "pki_revocation_ca_unavailable") from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("pki.revocation_persistence_failed")
        raise HTTPException(503, "pki_revocation_persistence_failed") from exc

    try:
        generate_crl(db)
    except (OSError, PKIConfigurationError, SQLAlchemyError) as exc:
        logger.exception(
            "pki.revocation_crl_publication_failed",
            extra={"serial_number": revocation["serial_number"]},
        )
        raise HTTPException(503, "pki_revocation_saved_crl_publication_pending") from exc
    return {"status": "revoked", **revocation}


@router.get("/root_ca.crt")
async def get_root_ca():
    """Serve the Root CA certificate in PEM (or DER) format."""
    root_path = Path(config.ROOT_CA_PATH)
    if not root_path.exists():
        return Response(content=b"Root CA not found", status_code=404)
    
    cert_data = root_path.read_bytes()
    return Response(
        content=cert_data,
        media_type="application/x-pem-file",
        headers={
            "Content-Disposition": "attachment; filename=root_ca.crt",
            "Cache-Control": "public, max-age=86400"
        }
    )


@router.post("/ocsp")
@router.get("/ocsp")
async def ocsp_responder():
    """Return tryLater so clients use the signed CRL as the revocation source."""
    # OCSP tryLater response (RFC 6960 Section 4.2.1)
    # responseStatus = tryLater (3)
    # This is a valid OCSP response that tells the client to use CRL instead
    try_later_response = bytes([0x30, 0x03, 0x0a, 0x01, 0x03])
    return Response(
        content=try_later_response,
        media_type="application/ocsp-response",
    )

