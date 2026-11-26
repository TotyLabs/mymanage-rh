import os
import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-security-remediations")

from api.notifications import get_notification_file
from services import document_service
from api import receipts


def test_document_status_change_is_audited_with_actor(monkeypatch):
    class FakeDB:
        def execute(self, statement, params=None):
            if "SELECT status" in str(statement):
                return SimpleNamespace(fetchone=lambda: SimpleNamespace(status="ACTIVE"))
            return SimpleNamespace(rowcount=1)

    audit_calls = []
    monkeypatch.setattr(document_service, "safe_transaction", lambda _db: nullcontext())
    monkeypatch.setattr(document_service, "audit", lambda *args: audit_calls.append(args))

    document_service.DocumentService.update_status(
        FakeDB(),
        "document-id",
        "organization-id",
        "ARCHIVED",
        actor_id="admin-id",
        actor_type="admin",
    )

    assert len(audit_calls) == 1
    _, organization_id, actor_type, actor_id, action, entity_id, data = audit_calls[0]
    assert (organization_id, actor_type, actor_id) == (
        "organization-id",
        "admin",
        "admin-id",
    )
    assert (action, entity_id) == ("COMPANY_DOCUMENT_STATUS_CHANGED", "document-id")
    assert data == {"status_before": "ACTIVE", "status_after": "ARCHIVED"}


def test_tos_acceptance_persists_only_the_server_configured_content_hash(monkeypatch):
    from api import auth
    import config

    executions = []
    audits = []

    class FakeDB:
        def execute(self, statement, params=None):
            executions.append((str(statement), params))

    monkeypatch.setattr(auth, "safe_transaction", lambda _db: nullcontext())
    monkeypatch.setattr(auth, "get_real_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(auth, "audit", lambda *args: audits.append(args))
    body = auth.AcceptTOSRequest(
        tos_version=config.TOS_VERSION,
        tos_content_sha256=config.TOS_CONTENT_SHA256,
    )
    user = {
        "id": "user-id",
        "organization_id": "organization-id",
        "role": "admin",
    }

    response = asyncio.run(auth.accept_tos(body, user, FakeDB(), object()))

    assert response == {"status": "success"}
    assert executions[0][1]["v"] == config.TOS_VERSION
    assert executions[0][1]["content_sha256"] == config.TOS_CONTENT_SHA256
    assert audits[0][-1]["content_sha256"] == config.TOS_CONTENT_SHA256

    stale_body = auth.AcceptTOSRequest(
        tos_version=config.TOS_VERSION,
        tos_content_sha256="0" * 64,
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(auth.accept_tos(stale_body, user, FakeDB(), object()))
    assert error.value.detail == "tos_content_outdated"


def test_notification_attachments_are_forced_downloads(tmp_path, monkeypatch):
    attachment = tmp_path / "attachment.html"
    attachment.write_text("<script>not executed</script>", encoding="utf-8")

    class FakeQuery:
        def filter(self, *_args):
            return self

        def first(self):
            return SimpleNamespace(
                file_path="notifications/org/id/attachment.html",
                sender_user_id="user-id",
                recipient_user_id=None,
            )

    class FakeDB:
        def query(self, *_args):
            return FakeQuery()

    monkeypatch.setattr(
        "api.notifications.safe_join_under_storage",
        lambda _path: str(attachment),
    )

    response = get_notification_file(
        "notification-id",
        FakeDB(),
        {"id": "user-id", "organization_id": "organization-id", "role": "employee"},
    )

    assert response.media_type == "application/octet-stream"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store"


def test_employee_pdf_matrix_escapes_user_markup():
    from services.employee_pdf_service import EmployeePDFService

    section = EmployeePDFService(None)._create_matrix_section(
        "Datos",
        [("Campo <b>", "<script>alert(1)</script> & texto")],
    )

    label = section._cellvalues[1][0][0]
    value = section._cellvalues[1][0][2]
    assert "&lt;b&gt;" in label.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; texto" == value.text


def test_webhook_signing_requires_a_strong_secret(monkeypatch):
    from services import webhook_service

    monkeypatch.setattr(webhook_service, "WEBHOOK_SECRET", "short")
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        webhook_service._sign_payload(b"payload")

    monkeypatch.setattr(webhook_service, "WEBHOOK_SECRET", "s" * 32)
    assert webhook_service._sign_payload(b"payload")


def test_otp_storage_does_not_persist_signature_bearer_token():
    from services.verification_service import VerificationService

    raw_token = "high-entropy-signature-bearer-token"
    stored = VerificationService.token_storage_value(raw_token)

    assert stored != raw_token
    assert stored.startswith("sha256:")
    assert VerificationService.token_storage_value(None) is None


def test_otp_account_resolution_rejects_ambiguous_email():
    from services.verification_service import VerificationService

    class FakeResult:
        def fetchall(self):
            return [SimpleNamespace(id="user-1"), SimpleNamespace(id="user-2")]

    class FakeDB:
        def execute(self, *_args, **_kwargs):
            return FakeResult()

    user, status = VerificationService._resolve_user(FakeDB(), " Person@Example.com ")

    assert user is None
    assert status == "ambiguous_user"


def test_user_signature_is_encrypted_with_tenant_and_purpose(monkeypatch, tmp_path):
    from api import signatures

    signature_path = tmp_path / "signature.png"
    signature_path.write_bytes(b"signature-image")
    captured = {}

    class FakeEncryptionService:
        def encrypt_file_in_place(self, path, **kwargs):
            captured["path"] = path
            captured.update(kwargs)
            return {"storage_path": "signatures/org/user/v1.png"}

    monkeypatch.setattr(signatures.config, "APP_ENCRYPTION_ENABLED", True)
    monkeypatch.setattr(
        signatures, "get_encryption_service", lambda: FakeEncryptionService()
    )

    result = signatures._encrypt_signature_if_enabled(
        signature_path,
        {"organization_id": "org-id"},
        "plaintext-hash",
    )

    assert result == {"storage_path": "signatures/org/user/v1.png"}
    assert captured["organization_id"] == "org-id"
    assert captured["purpose"] == "user_signature_image"
    assert captured["plaintext_sha256"] == "plaintext-hash"


def test_user_signature_reads_decrypt_to_a_temporary_file(monkeypatch, tmp_path):
    from api import signatures

    encrypted_path = tmp_path / "v1.png"
    encrypted_path.write_bytes(b"ciphertext")
    plaintext_path = tmp_path / "decrypted.png"
    plaintext_path.write_bytes(b"signature-image")
    captured = {}

    class FakeEncryptionService:
        def get_metadata_for_path(self, _db, _path, organization_id):
            assert organization_id == "org-id"
            return {
                "purpose": "user_signature_image",
                "plaintext_sha256": "signature-hash",
            }

        def decrypt_file_to_temp(self, _db, _path, **kwargs):
            captured.update(kwargs)
            return plaintext_path

    monkeypatch.setattr(
        signatures, "get_encryption_service", lambda: FakeEncryptionService()
    )

    resolved, cleanup_path = signatures._decrypt_signature_if_needed(
        object(),
        encrypted_path,
        {"id": "user-id", "organization_id": "org-id", "role": "employee"},
        "signature-hash",
    )

    assert resolved == plaintext_path
    assert cleanup_path == plaintext_path
    assert captured["purpose"] == "user_signature_image"
    assert captured["expected_plaintext_sha256"] == "signature-hash"
    assert captured["actor_id"] == "user-id"


def test_bulk_receipt_delete_blocks_employee_signed_and_processing_rows(monkeypatch):
    rows = [
        SimpleNamespace(
            id="employee-signed", receipt_pdf_path=None, status="pending",
            signed_at=None, employee_signed_at="signed", employer_signed_at=None,
            processing_signature=False, has_evidence=False,
        ),
        SimpleNamespace(
            id="processing", receipt_pdf_path=None, status="pending",
            signed_at=None, employee_signed_at=None, employer_signed_at=None,
            processing_signature=True, has_evidence=False,
        ),
        SimpleNamespace(
            id="unsigned", receipt_pdf_path=None, status="pending",
            signed_at=None, employee_signed_at=None, employer_signed_at=None,
            processing_signature=False, has_evidence=False,
        ),
    ]
    updates = []

    class FakeResult:
        def __init__(self, result_rows):
            self.result_rows = result_rows

        def fetchall(self):
            return self.result_rows

    class FakeDB:
        def execute(self, statement, params=None):
            if "SELECT id, receipt_pdf_path" in str(statement):
                return FakeResult(rows)
            if "UPDATE payroll_receipts" in str(statement):
                updates.append(params)
                return FakeResult([SimpleNamespace(id="unsigned")])
            raise AssertionError(f"Unexpected query: {statement}")

    monkeypatch.setattr(receipts, "safe_transaction", lambda _db: nullcontext())
    monkeypatch.setattr(receipts, "audit", lambda *_args, **_kwargs: None)

    response = asyncio.run(receipts.bulk_delete_receipts(
        {"ids": [row.id for row in rows]},
        {"organization_id": "org-id", "id": "admin-id"},
        FakeDB(),
    ))

    assert response["deleted_count"] == 1
    assert {item["id"] for item in response["blocked"]} == {
        "employee-signed", "processing"
    }
    assert updates[0]["ids"] == ["unsigned"]
