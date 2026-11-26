import asyncio
import hashlib
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-hardening-tests")

from api import labor_models, receipts, verification
from api import notifications
from models.enums import UserStatus
import payroll_core


def test_otp_failure_is_audited_before_error_is_raised(monkeypatch):
    events = []

    @contextmanager
    def transaction(_db):
        events.append("begin")
        try:
            yield
        except Exception:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    monkeypatch.setattr(verification, "safe_transaction", transaction)
    monkeypatch.setattr(
        verification.VerificationService,
        "verify_code",
        lambda *_args, **_kwargs: (False, "code_incorrect"),
    )
    monkeypatch.setattr(verification, "audit", lambda *_args, **_kwargs: events.append("audit"))

    endpoint = verification.verify_otp.__wrapped__
    body = verification.VerifyOtpRequest(email="person@example.com", code="000000")
    with pytest.raises(HTTPException) as error:
        asyncio.run(endpoint(body, SimpleNamespace(), object()))

    assert error.value.status_code == 400
    assert events == ["begin", "audit", "commit"]


def test_redis_cached_session_is_rejected_after_db_revocation(monkeypatch):
    deleted = []

    class FakeRedis:
        def get_session(self, _token_hash):
            return {
                "user_id": "user-id",
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            }

        def delete_session(self, token_hash):
            deleted.append(token_hash)

    class FakeDB:
        def execute(self, *_args, **_kwargs):
            return SimpleNamespace(fetchone=lambda: None)

    monkeypatch.setattr(payroll_core, "redis_service", FakeRedis())
    assert payroll_core.get_current_user(FakeDB(), "some-session-token") is None
    assert len(deleted) == 1


def test_unencrypted_pdf_hash_is_checked_before_serving(monkeypatch, tmp_path):
    pdf_path = tmp_path / "receipt.pdf"
    pdf_path.write_bytes(b"%PDF-1.7\noriginal")
    monkeypatch.setattr(receipts, "_encryption_metadata_exists", lambda *_args: False)

    with pytest.raises(HTTPException) as error:
        receipts._maybe_decrypted_file_response(
            object(),
            pdf_path,
            organization_id="org-id",
            user={"id": "user-id"},
            purpose="signed_receipt_pdf",
            media_type="application/pdf",
            expected_plaintext_sha256="0" * 64,
        )

    assert error.value.detail == "pdf_integrity_check_failed"


def test_encryption_error_removes_unencrypted_upload(monkeypatch, tmp_path):
    upload_path = tmp_path / "payment-proof.pdf"
    upload_path.write_bytes(b"plaintext")

    class FakeEncryptionService:
        def encrypt_file_in_place(self, *_args, **_kwargs):
            raise receipts.EncryptionError("encryption_failed")

    monkeypatch.setattr(receipts.config, "APP_ENCRYPTION_ENABLED", True)
    monkeypatch.setattr(receipts, "get_encryption_service", FakeEncryptionService)

    with pytest.raises(HTTPException) as error:
        receipts._encrypt_uploaded_file_or_503(
            object(),
            upload_path,
            organization_id="org-id",
            actor_id="user-id",
            actor_type="admin",
            purpose="payment_receipt",
        )

    assert error.value.status_code == 503
    assert not upload_path.exists()


def test_labor_pdf_download_rejects_hash_mismatch(monkeypatch, tmp_path):
    pdf_path = tmp_path / "labor.pdf"
    pdf_path.write_bytes(b"%PDF-1.7\nchanged")
    monkeypatch.setattr(labor_models, "safe_join_under_storage", lambda _path: str(pdf_path))
    expected_hash = hashlib.sha256(b"%PDF-1.7\noriginal").hexdigest()
    row = {
        "id": "document-id",
        "final_pdf_path": None,
        "rendered_pdf_path": "labor_models/document/rendered.pdf",
        "final_pdf_sha256": None,
        "rendered_pdf_sha256": expected_hash,
    }

    with pytest.raises(HTTPException) as error:
        labor_models._verified_labor_pdf(row, row["rendered_pdf_path"])

    assert error.value.detail == "labor_document_integrity_check_failed"


def test_labor_pdf_verification_decrypts_with_expected_purpose_and_hash(
    monkeypatch, tmp_path
):
    encrypted_path = tmp_path / "labor.enc"
    encrypted_path.write_bytes(b"ciphertext")
    decrypted_path = tmp_path / "labor.pdf"
    decrypted_path.write_bytes(b"%PDF-1.7\noriginal")
    expected_hash = hashlib.sha256(decrypted_path.read_bytes()).hexdigest()
    captured = {}

    class FakeEncryptionService:
        def get_metadata_for_path(self, _db, path, organization_id):
            assert path == encrypted_path
            assert organization_id == "organization-id"
            return {"purpose": "labor_model_rendered_pdf"}

        def decrypt_file_to_temp(self, _db, path, **kwargs):
            assert path == encrypted_path
            captured.update(kwargs)
            return decrypted_path

    monkeypatch.setattr(
        labor_models, "safe_join_under_storage", lambda _path: str(encrypted_path)
    )
    monkeypatch.setattr(
        labor_models, "get_encryption_service", lambda: FakeEncryptionService()
    )
    row = {
        "id": "document-id",
        "final_pdf_path": None,
        "rendered_pdf_path": "labor_models/org/doc/rendered.pdf",
        "final_pdf_sha256": None,
        "rendered_pdf_sha256": expected_hash,
    }

    path, cleanup_path = labor_models._verified_labor_pdf(
        row,
        row["rendered_pdf_path"],
        object(),
        "organization-id",
        "admin-id",
    )

    assert path == decrypted_path
    assert cleanup_path == decrypted_path
    assert captured["purpose"] == "labor_model_rendered_pdf"
    assert captured["expected_plaintext_sha256"] == expected_hash
    assert captured["actor_id"] == "admin-id"


def test_notification_attachment_requires_conversation_participation(monkeypatch, tmp_path):
    attachment = tmp_path / "attachment.bin"
    attachment.write_bytes(b"private")

    class FakeQuery:
        def filter(self, *_args):
            return self

        def first(self):
            return SimpleNamespace(
                file_path="notifications/org/id/attachment.bin",
                sender_user_id="sender-id",
                recipient_user_id="recipient-id",
            )

    class FakeDB:
        def query(self, *_args):
            return FakeQuery()

    monkeypatch.setattr(
        notifications,
        "safe_join_under_storage",
        lambda _path: str(attachment),
    )

    with pytest.raises(HTTPException) as error:
        notifications.get_notification_file(
            "notification-id",
            FakeDB(),
            {"id": "other-user", "organization_id": "org-id", "role": "employee"},
        )

    assert error.value.status_code == 404


def test_otp_session_status_is_declared_in_model_enum():
    assert UserStatus.otp_session.value == "otp_session"
