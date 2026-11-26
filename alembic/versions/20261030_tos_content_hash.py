"""Persist the hash of the terms text accepted by each user.

Revision ID: 20261030_tos_content_hash
Revises: 20261029_pki_certificate_revocations
"""

from alembic import op
import sqlalchemy as sa


revision = "20261030_tos_content_hash"
down_revision = "20261029_pki_certificate_revocations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("tos_content_sha256", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    raise RuntimeError(
        "TOS acceptance hashes are legal audit evidence and must be retained."
    )
