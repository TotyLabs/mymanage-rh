"""
services/pki_service.py

Minimal internal PKI for Dircom Payroll.
Functions for Root CA generation and signing certificate issuance via cryptography.
"""

import os
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import text
from sqlalchemy.orm import Session

import config


class PKIConfigurationError(RuntimeError):
    """Raised when CA material is missing or inconsistent."""


class InvalidRevocationCertificate(ValueError):
    """Raised when a certificate is not a valid end-entity certificate for this CA."""


class CertificateAlreadyRevoked(ValueError):
    """Raised when the same CA certificate has already been revoked."""


class CertificateRevokedError(RuntimeError):
    """Raised when the configured signing certificate has been revoked."""


CRL_REASONS = {
    "unspecified": x509.ReasonFlags.unspecified,
    "key_compromise": x509.ReasonFlags.key_compromise,
    "ca_compromise": x509.ReasonFlags.ca_compromise,
    "affiliation_changed": x509.ReasonFlags.affiliation_changed,
    "superseded": x509.ReasonFlags.superseded,
    "cessation_of_operation": x509.ReasonFlags.cessation_of_operation,
    "certificate_hold": x509.ReasonFlags.certificate_hold,
    "privilege_withdrawn": x509.ReasonFlags.privilege_withdrawn,
    "aa_compromise": x509.ReasonFlags.aa_compromise,
}


def _lock_revocation_state(db: Session) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(9137813, 1)"))


def _save_pem(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    path.chmod(0o600)


def _load_root_material():
    root_key_path = Path(config.ROOT_KEY_PATH)
    root_cert_path = Path(config.ROOT_CA_PATH)
    if not root_key_path.is_file() or not root_cert_path.is_file():
        raise PKIConfigurationError("pki_root_material_missing")
    if not config.X509_P12_PASSWORD:
        raise PKIConfigurationError("pki_root_key_password_missing")

    try:
        root_key = serialization.load_pem_private_key(
            root_key_path.read_bytes(),
            password=config.X509_P12_PASSWORD.encode(),
        )
        root_cert = x509.load_pem_x509_certificate(root_cert_path.read_bytes())
    except (OSError, ValueError, TypeError) as exc:
        raise PKIConfigurationError("pki_root_material_unreadable") from exc

    if not isinstance(root_key, rsa.RSAPrivateKey) or not isinstance(
        root_cert.public_key(), rsa.RSAPublicKey
    ):
        raise PKIConfigurationError("unsupported_pki_root_key_type")
    if root_key.public_key().public_numbers() != root_cert.public_key().public_numbers():
        raise PKIConfigurationError("pki_root_key_certificate_mismatch")
    return root_key, root_cert


def _verify_certificate_issued_by_root(cert: x509.Certificate, root_cert: x509.Certificate):
    if cert.issuer != root_cert.subject:
        raise InvalidRevocationCertificate("certificate_issuer_mismatch")
    root_public_key = root_cert.public_key()
    if not isinstance(root_public_key, rsa.RSAPublicKey):
        raise InvalidRevocationCertificate("unsupported_pki_root_key_type")
    try:
        root_public_key.verify(
            cert.signature,
            cert.tbs_certificate_bytes,
            padding.PKCS1v15(),
            cert.signature_hash_algorithm,
        )
    except InvalidSignature as exc:
        raise InvalidRevocationCertificate("certificate_signature_invalid") from exc


def _read_revocation_rows(db: Session, issuer_fingerprint: str):
    return db.execute(
        text("""
            SELECT serial_number, revoked_at, reason
            FROM pki_certificate_revocations
            WHERE issuer_fingerprint = :issuer_fingerprint
            ORDER BY revoked_at, serial_number
        """),
        {"issuer_fingerprint": issuer_fingerprint},
    ).mappings().all()


def revoke_certificate(
    db: Session,
    certificate_pem: str,
    *,
    actor_id: str,
    reason: str,
) -> dict:
    if reason not in CRL_REASONS:
        raise InvalidRevocationCertificate("invalid_revocation_reason")
    try:
        cert = x509.load_pem_x509_certificate(certificate_pem.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as exc:
        raise InvalidRevocationCertificate("invalid_certificate_pem") from exc

    root_key, root_cert = _load_root_material()
    del root_key
    _verify_certificate_issued_by_root(cert, root_cert)
    if cert.fingerprint(hashes.SHA256()) == root_cert.fingerprint(hashes.SHA256()):
        raise InvalidRevocationCertificate("cannot_revoke_root_certificate")
    try:
        if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise InvalidRevocationCertificate("cannot_revoke_ca_certificate")
    except x509.ExtensionNotFound as exc:
        raise InvalidRevocationCertificate("certificate_basic_constraints_missing") from exc

    issuer_fingerprint = root_cert.fingerprint(hashes.SHA256()).hex()
    certificate_fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    serial_number = str(cert.serial_number)
    revoked_at = datetime.now(timezone.utc)
    _lock_revocation_state(db)
    inserted = db.execute(
        text("""
            INSERT INTO pki_certificate_revocations (
                issuer_fingerprint, serial_number, certificate_fingerprint,
                revoked_at, reason, actor_user_id
            ) VALUES (
                :issuer_fingerprint, :serial_number, :certificate_fingerprint,
                :revoked_at, :reason, :actor_user_id
            )
            ON CONFLICT (issuer_fingerprint, serial_number) DO NOTHING
            RETURNING id
        """),
        {
            "issuer_fingerprint": issuer_fingerprint,
            "serial_number": serial_number,
            "certificate_fingerprint": certificate_fingerprint,
            "revoked_at": revoked_at,
            "reason": reason,
            "actor_user_id": str(actor_id),
        },
    ).first()
    if not inserted:
        db.rollback()
        raise CertificateAlreadyRevoked("certificate_already_revoked")
    db.commit()
    return {
        "serial_number": serial_number,
        "certificate_fingerprint": certificate_fingerprint,
        "issuer_fingerprint": issuer_fingerprint,
        "revoked_at": revoked_at.isoformat(),
        "reason": reason,
    }


def generate_root_ca():
    """Generates a long-lived self-signed Root CA (v3 Hardened)."""
    root_key_path = Path(config.ROOT_KEY_PATH)
    root_cert_path = Path(config.ROOT_CA_PATH)

    if root_cert_path.exists() and root_key_path.exists():
        return str(root_cert_path)

    # 1. Generate Private Key (4096 for Root)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)

    # 2. Structure Subject/Issuer
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
        x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Buenos Aires"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "MyManageRH"),
        x509.NameAttribute(NameOID.COMMON_NAME, "MyManageRH Root CA"),
    ])

    # 3. Create Certificate with proper CA extensions
    now = datetime.now(timezone.utc)
    cert_builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True,
                crl_sign=True, encipher_only=False, decipher_only=False
            ),
            critical=True
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(private_key.public_key()), critical=False)
    )

    # Phase 5.2: Revocation Information (Self-referencing for Root)
    base_url = config.BASE_PUBLIC_URL
    cert_builder = cert_builder.add_extension(
        x509.CRLDistributionPoints([
            x509.DistributionPoint(
                full_name=[x509.UniformResourceIdentifier(f"{base_url}/pki/root_ca.crl")],
                relative_name=None,
                reasons=None,
                crl_issuer=None,
            )
        ]),
        critical=False
    )

    cert = cert_builder.sign(private_key, hashes.SHA256())

    # 4. Persistence — Root CA key MUST be encrypted. No fallback.
    root_key_password = config.X509_P12_PASSWORD.encode() if config.X509_P12_PASSWORD else None
    if not root_key_password:
        raise RuntimeError("Cannot generate Root CA: X509_P12_PASSWORD is not set. Set it in .env before PKI initialization.")
    _save_pem(root_key_path, private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.BestAvailableEncryption(root_key_password),
    ))
    _save_pem(root_cert_path, cert.public_bytes(serialization.Encoding.PEM))

    return str(root_cert_path)

def _load_root_certificate():
    root_cert_path = Path(config.ROOT_CA_PATH)
    if not root_cert_path.is_file():
        raise PKIConfigurationError("pki_root_certificate_missing")
    try:
        return x509.load_pem_x509_certificate(root_cert_path.read_bytes())
    except (OSError, ValueError) as exc:
        raise PKIConfigurationError("pki_root_certificate_unreadable") from exc


def _current_crl_matches(crl_path: Path, root_cert: x509.Certificate, rows, now: datetime):
    try:
        crl = x509.load_der_x509_crl(crl_path.read_bytes())
        root_public_key = root_cert.public_key()
        if not isinstance(root_public_key, rsa.RSAPublicKey):
            return False
        if (
            crl.issuer != root_cert.subject
            or crl.next_update_utc is None
            or crl.next_update_utc <= now
            or crl.last_update_utc > now + timedelta(minutes=5)
        ):
            return False
        root_public_key.verify(
            crl.signature,
            crl.tbs_certlist_bytes,
            padding.PKCS1v15(),
            crl.signature_hash_algorithm,
        )
        current_serials = {
            entry.serial_number for entry in crl
        }
        expected_serials = {int(row["serial_number"]) for row in rows}
        return current_serials == expected_serials
    except (InvalidSignature, OSError, TypeError, ValueError):
        return False


def ensure_crl_current(db: Session):
    """Serve a valid CRL only when it exactly matches persisted revocations."""
    _lock_revocation_state(db)
    root_cert = _load_root_certificate()
    issuer_fingerprint = root_cert.fingerprint(hashes.SHA256()).hex()
    rows = _read_revocation_rows(db, issuer_fingerprint)
    crl_path = Path(config.X509_CRL_PATH)
    if crl_path.is_file() and _current_crl_matches(
        crl_path, root_cert, rows, datetime.now(timezone.utc)
    ):
        return str(crl_path)
    return generate_crl(db, revocation_rows=rows)


def generate_crl(db: Session, *, revocation_rows=None):
    """Regenerates and atomically publishes the CRL from persisted revocations."""
    if revocation_rows is None:
        _lock_revocation_state(db)
    crl_path = Path(config.X509_CRL_PATH)
    root_key, root_cert = _load_root_material()
    issuer_fingerprint = root_cert.fingerprint(hashes.SHA256()).hex()
    rows = (
        list(revocation_rows)
        if revocation_rows is not None
        else _read_revocation_rows(db, issuer_fingerprint)
    )

    now = datetime.now(timezone.utc)
    crl_builder = x509.CertificateRevocationListBuilder()
    crl_builder = crl_builder.issuer_name(root_cert.subject)
    crl_builder = crl_builder.last_update(now)
    crl_builder = crl_builder.next_update(now + timedelta(days=1))
    
    crl_builder = crl_builder.add_extension(
        x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
        critical=False
    )

    for row in rows:
        try:
            serial_number = int(row["serial_number"])
            revoked_at = row["revoked_at"]
            if isinstance(revoked_at, str):
                revoked_at = datetime.fromisoformat(revoked_at)
            if revoked_at.tzinfo is not None:
                revoked_at = revoked_at.astimezone(timezone.utc).replace(tzinfo=None)
            reason = CRL_REASONS[row["reason"]]
            revoked_certificate = (
                x509.RevokedCertificateBuilder()
                .serial_number(serial_number)
                .revocation_date(revoked_at)
            )
            if reason != x509.ReasonFlags.unspecified:
                revoked_certificate = revoked_certificate.add_extension(
                    x509.CRLReason(reason),
                    critical=False,
                )
            crl_builder = crl_builder.add_revoked_certificate(revoked_certificate.build())
        except (KeyError, TypeError, ValueError) as exc:
            raise PKIConfigurationError("invalid_pki_revocation_record") from exc
    
    crl = crl_builder.sign(root_key, hashes.SHA256())
    crl_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=f".{crl_path.name}.", dir=crl_path.parent)
    try:
        with os.fdopen(fd, "wb") as crl_file:
            crl_file.write(crl.public_bytes(serialization.Encoding.DER))
            crl_file.flush()
            os.fsync(crl_file.fileno())
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, crl_path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
    return str(crl_path)


def acquire_signing_certificate_guard(cert: x509.Certificate) -> Session:
    """Locks revocation updates until this signer finishes creating a signature."""
    from payroll_core import SessionLocal

    _, root_cert = _load_root_material()
    _verify_certificate_issued_by_root(cert, root_cert)
    db = SessionLocal()
    try:
        _lock_revocation_state(db)
        revoked = db.execute(
            text("""
                SELECT 1
                FROM pki_certificate_revocations
                WHERE issuer_fingerprint = :issuer_fingerprint
                  AND serial_number = :serial_number
                LIMIT 1
            """),
            {
                "issuer_fingerprint": root_cert.fingerprint(hashes.SHA256()).hex(),
                "serial_number": str(cert.serial_number),
            },
        ).first()
        if revoked:
            raise CertificateRevokedError("signing_certificate_revoked")
        return db
    except Exception:
        db.rollback()
        db.close()
        raise

def issue_signing_cert():
    """Issues a sub-certificate signed by the Root CA and packages into P12."""
    root_key_path = Path(config.ROOT_KEY_PATH)
    root_cert_path = Path(config.ROOT_CA_PATH)
    p12_path = Path(config.X509_P12_PATH)
    
    # Ensure Root exists
    if not root_cert_path.exists():
        generate_root_ca()

    root_key_password = config.X509_P12_PASSWORD.encode() if config.X509_P12_PASSWORD else None
    with open(root_key_path, "rb") as f:
        root_key = serialization.load_pem_private_key(f.read(), password=root_key_password)
    with open(root_cert_path, "rb") as f:
        root_cert = x509.load_pem_x509_certificate(f.read())

    # 1. Generate Signer Key
    signer_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    # 2. Structure Signer Subject
    subject = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
        x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Buenos Aires"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "MyManageRH"),
        x509.NameAttribute(NameOID.COMMON_NAME, "MyManageRH Signer Entity"),
    ])

    # 3. Create Sub-Certificate with Adobe/PyHanko compliant extensions
    now = datetime.now(timezone.utc)
    base_url = config.BASE_PUBLIC_URL
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(root_cert.subject)
        .public_key(signer_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=1825))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=True, key_encipherment=True,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False
            ),
            critical=True
        )
        .add_extension(
            x509.ExtendedKeyUsage([
                x509.oid.ExtendedKeyUsageOID.CLIENT_AUTH,
                x509.oid.ExtendedKeyUsageOID.EMAIL_PROTECTION,
                x509.ObjectIdentifier("1.3.6.1.5.5.7.3.3"),   # Code Signing
                x509.ObjectIdentifier("1.3.6.1.4.1.311.10.3.12"), # MS Doc Signing
                x509.ObjectIdentifier("1.2.840.113583.1.1.5"), # Adobe Doc Trust
            ]),
            critical=False
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(signer_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
        # Phase 5.2: Revocation Extensions
        .add_extension(
            x509.CRLDistributionPoints([
                x509.DistributionPoint(
                    full_name=[x509.UniformResourceIdentifier(f"{base_url}/pki/root_ca.crl")],
                    relative_name=None,
                    reasons=None,
                    crl_issuer=None,
                )
            ]),
            critical=False
        )
        .add_extension(
            x509.AuthorityInformationAccess([
                x509.AccessDescription(
                    x509.oid.AuthorityInformationAccessOID.OCSP,
                    x509.UniformResourceIdentifier(f"{base_url}/pki/ocsp")
                ),
                x509.AccessDescription(
                    x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                    x509.UniformResourceIdentifier(f"{base_url}/pki/root_ca.crt")
                )
            ]),
            critical=False
        )
        .sign(root_key, hashes.SHA256())
    )

    # 4. Generate P12 Bundle
    from cryptography.hazmat.primitives.serialization import pkcs12
    p12_password = config.X509_P12_PASSWORD.encode() if config.X509_P12_PASSWORD else None
    if not p12_password:
        raise RuntimeError("Cannot issue signing certificate: X509_P12_PASSWORD is required.")
    
    p12_data = pkcs12.serialize_key_and_certificates(
        b"MyManageRH Signer",
        signer_key,
        cert,
        [root_cert],
        serialization.BestAvailableEncryption(p12_password)
    )
    
    # Save P12
    p12_path.parent.mkdir(parents=True, exist_ok=True)
    p12_path.write_bytes(p12_data)
    p12_path.chmod(0o600)
    
    # Also save legacy PEMs for backward compat if config paths are different
    if str(config.CERT_PATH) != str(p12_path):
        _save_pem(config.CERT_PATH, cert.public_bytes(serialization.Encoding.PEM))

    return str(p12_path)
