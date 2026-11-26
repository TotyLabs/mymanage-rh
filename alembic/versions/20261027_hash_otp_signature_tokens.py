"""Hash signature tokens stored with OTP verification rows.

Revision ID: 20261027_hash_otp_signature_tokens
Revises: 20261026_add_otp_session_user_status
"""

import hashlib

import sqlalchemy as sa
from alembic import op


revision = "20261027_hash_otp_signature_tokens"
down_revision = "20261026_add_otp_session_user_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE verification_codes IN ACCESS EXCLUSIVE MODE"))
    rows = connection.execute(sa.text("""
        SELECT id, signature_token
        FROM verification_codes
        WHERE signature_token IS NOT NULL
          AND signature_token !~ '^sha256:[0-9a-f]{64}$'
    """)).fetchall()
    for row in rows:
        token_hash = "sha256:" + hashlib.sha256(
            row.signature_token.encode("utf-8")
        ).hexdigest()
        connection.execute(
            sa.text("""
                UPDATE verification_codes
                SET signature_token = :token_hash
                WHERE id = :id AND signature_token = :raw_token
            """),
            {"id": row.id, "raw_token": row.signature_token, "token_hash": token_hash},
        )


def downgrade() -> None:
    # Raw bearer tokens are intentionally unrecoverable from their digests.
    pass
