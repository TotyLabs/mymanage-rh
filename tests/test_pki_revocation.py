import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import declarative_base, sessionmaker

import config
import payroll_core
from api.pki import RevokeCertificateRequest, create_revocation, get_crl
from services import pki_service, x509_service


Base = declarative_base()


class _RevocationRecord(Base):
    __tablename__ = "pki_certificate_revocations"

    id = Column(Integer, primary_key=True)
    issuer_fingerprint = Column(String(64), nullable=False)
    serial_number = Column(Text, nullable=False)
    certificate_fingerprint = Column(String(64), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    reason = Column(Text, nullable=False)
    actor_user_id = Column(Text)

    __table_args__ = (
        UniqueConstraint("issuer_fingerprint", "serial_number"),
        UniqueConstraint("certificate_fingerprint"),
    )


def _create_ca_and_leaf(tmp_path, monkeypatch):
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Root CA")])
    now = datetime.now(timezone.utc)
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=None,
                decipher_only=None,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Signer")]))
        .issuer_name(ca_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    key_path = tmp_path / "root_key.pem"
    cert_path = tmp_path / "root_ca.crt"
    crl_path = tmp_path / "root_ca.crl"
    key_path.write_bytes(
        ca_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"test-root-password"),
        )
    )
    cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    monkeypatch.setattr(config, "ROOT_KEY_PATH", str(key_path))
    monkeypatch.setattr(config, "ROOT_CA_PATH", str(cert_path))
    monkeypatch.setattr(config, "X509_CRL_PATH", str(crl_path))
    monkeypatch.setattr(config, "X509_P12_PASSWORD", "test-root-password")
    return ca_cert, leaf_cert


@pytest.fixture
def revocation_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_revoke_persists_certificate_and_publishes_signed_crl(
    tmp_path, monkeypatch, revocation_db
):
    ca_cert, leaf_cert = _create_ca_and_leaf(tmp_path, monkeypatch)
    certificate_pem = leaf_cert.public_bytes(serialization.Encoding.PEM).decode("ascii")

    saved = pki_service.revoke_certificate(
        revocation_db,
        certificate_pem,
        actor_id="operator-user",
        reason="key_compromise",
    )
    crl_path = pki_service.ensure_crl_current(revocation_db)
    published_mtime = tmp_path.joinpath("root_ca.crl").stat().st_mtime_ns
    assert pki_service.ensure_crl_current(revocation_db) == crl_path
    assert tmp_path.joinpath("root_ca.crl").stat().st_mtime_ns == published_mtime
    crl = x509.load_der_x509_crl(tmp_path.joinpath("root_ca.crl").read_bytes())
    revoked = crl.get_revoked_certificate_by_serial_number(leaf_cert.serial_number)

    assert saved["serial_number"] == str(leaf_cert.serial_number)
    assert revoked is not None
    assert revoked.extensions.get_extension_for_class(x509.CRLReason).value.reason == x509.ReasonFlags.key_compromise
    ca_cert.public_key().verify(
        crl.signature,
        crl.tbs_certlist_bytes,
        padding.PKCS1v15(),
        crl.signature_hash_algorithm,
    )

    class FakeResponse:
        status_code = 200
        content = tmp_path.joinpath("root_ca.crl").read_bytes()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return FakeResponse()

    monkeypatch.setattr(x509_service.httpx, "Client", FakeClient)
    assert x509_service.check_crl(leaf_cert, ca_cert, "https://test.invalid/crl") == "revoked"

    class TamperedResponse(FakeResponse):
        content = bytes(bytearray(FakeResponse.content[:-1]) + bytes([FakeResponse.content[-1] ^ 1]))

    monkeypatch.setattr(
        x509_service.httpx,
        "Client",
        lambda **kwargs: type(
            "FakeTamperedClient",
            (),
            {
                "__enter__": lambda self: self,
                "__exit__": lambda self, *args: False,
                "get": lambda self, url: TamperedResponse(),
            },
        )(),
    )
    assert x509_service.check_crl(leaf_cert, ca_cert, "https://test.invalid/crl") == "unknown"


def test_duplicate_revocation_is_rejected(tmp_path, monkeypatch, revocation_db):
    _, leaf_cert = _create_ca_and_leaf(tmp_path, monkeypatch)
    certificate_pem = leaf_cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    pki_service.revoke_certificate(
        revocation_db,
        certificate_pem,
        actor_id="operator-user",
        reason="unspecified",
    )

    with pytest.raises(pki_service.CertificateAlreadyRevoked):
        pki_service.revoke_certificate(
            revocation_db,
            certificate_pem,
            actor_id="operator-user",
            reason="unspecified",
        )


def test_revocation_rejects_certificate_from_another_ca(tmp_path, monkeypatch, revocation_db):
    _create_ca_and_leaf(tmp_path, monkeypatch)
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    other_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Other CA")])
    other_leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Other Signer")]))
        .issuer_name(other_name)
        .public_key(rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(other_key, hashes.SHA256())
    )

    with pytest.raises(pki_service.InvalidRevocationCertificate, match="certificate_issuer_mismatch"):
        pki_service.revoke_certificate(
            revocation_db,
            other_leaf.public_bytes(serialization.Encoding.PEM).decode("ascii"),
            actor_id="operator-user",
            reason="unspecified",
        )


def test_signing_status_reads_persisted_revocations(
    tmp_path, monkeypatch, revocation_db
):
    _, leaf_cert = _create_ca_and_leaf(tmp_path, monkeypatch)
    engine = revocation_db.get_bind()
    session_factory = sessionmaker(bind=engine)
    monkeypatch.setattr(payroll_core, "SessionLocal", session_factory)

    guard = pki_service.acquire_signing_certificate_guard(leaf_cert)
    guard.rollback()
    guard.close()
    pki_service.revoke_certificate(
        revocation_db,
        leaf_cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        actor_id="operator-user",
        reason="key_compromise",
    )

    with pytest.raises(pki_service.CertificateRevokedError):
        pki_service.acquire_signing_certificate_guard(leaf_cert)


def test_signing_status_fails_closed_when_revocation_table_is_unavailable(
    tmp_path, monkeypatch
):
    _, leaf_cert = _create_ca_and_leaf(tmp_path, monkeypatch)
    engine = create_engine("sqlite://")
    session_factory = sessionmaker(bind=engine)
    monkeypatch.setattr(payroll_core, "SessionLocal", session_factory)

    try:
        with pytest.raises(OperationalError):
            pki_service.acquire_signing_certificate_guard(leaf_cert)
    finally:
        engine.dispose()


def test_revocation_endpoint_requires_allowlisted_operator(revocation_db, monkeypatch):
    body = RevokeCertificateRequest(
        certificate_pem="invalid certificate material " * 3,
        reason="unspecified",
    )
    monkeypatch.setattr(config, "PKI_REVOCATION_OPERATOR_USER_IDS", frozenset())

    with pytest.raises(HTTPException) as unavailable:
        asyncio.run(create_revocation(body, user={"id": "operator-user"}, db=revocation_db))
    assert unavailable.value.status_code == 503

    monkeypatch.setattr(
        config, "PKI_REVOCATION_OPERATOR_USER_IDS", frozenset({"authorized-user"})
    )
    with pytest.raises(HTTPException) as forbidden:
        asyncio.run(create_revocation(body, user={"id": "other-user"}, db=revocation_db))
    assert forbidden.value.status_code == 403


def test_allowlisted_operator_revokes_and_publishes_crl(
    tmp_path, monkeypatch, revocation_db
):
    _, leaf_cert = _create_ca_and_leaf(tmp_path, monkeypatch)
    monkeypatch.setattr(
        config, "PKI_REVOCATION_OPERATOR_USER_IDS", frozenset({"operator-user"})
    )
    body = RevokeCertificateRequest(
        certificate_pem=leaf_cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        reason="superseded",
    )

    result = asyncio.run(
        create_revocation(
            body,
            user={"id": "operator-user"},
            db=revocation_db,
        )
    )
    response = asyncio.run(get_crl(revocation_db))
    crl = x509.load_der_x509_crl(response.body)

    assert result["status"] == "revoked"
    assert result["reason"] == "superseded"
    assert crl.get_revoked_certificate_by_serial_number(leaf_cert.serial_number) is not None
