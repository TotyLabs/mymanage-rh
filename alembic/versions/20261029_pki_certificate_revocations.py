"""Persist certificate revocations used to build the CA CRL.

Revision ID: 20261029_pki_certificate_revocations
Revises: 20261028_serialize_audit_hash_chain
"""

from alembic import op
import sqlalchemy as sa


revision = "20261029_pki_certificate_revocations"
down_revision = "20261028_serialize_audit_hash_chain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pki_certificate_revocations",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuid_generate_v4()"), nullable=False),
        sa.Column("issuer_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("serial_number", sa.Text(), nullable=False),
        sa.Column("certificate_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reason", sa.Text(), server_default=sa.text("'unspecified'"), nullable=False),
        sa.Column("actor_user_id", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "issuer_fingerprint",
            "serial_number",
            name="uq_pki_revocation_issuer_serial",
        ),
        sa.UniqueConstraint(
            "certificate_fingerprint",
            name="uq_pki_revocation_certificate_fingerprint",
        ),
        sa.CheckConstraint(
            "reason IN ('unspecified', 'key_compromise', 'ca_compromise', "
            "'affiliation_changed', 'superseded', 'cessation_of_operation', "
            "'certificate_hold', 'privilege_withdrawn', 'aa_compromise')",
            name="ck_pki_revocation_reason",
        ),
    )
    op.create_index(
        "idx_pki_revocation_issuer_serial",
        "pki_certificate_revocations",
        ["issuer_fingerprint", "serial_number"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "PKI revocation records must be retained; export and review them before removal."
    )
