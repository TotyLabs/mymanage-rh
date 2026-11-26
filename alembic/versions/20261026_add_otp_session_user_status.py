"""add otp_session to user_status

Revision ID: 20261026_add_otp_session_user_status
Revises: 20261025_employee_legajo_signatures
"""

from alembic import op


revision = "20261026_add_otp_session_user_status"
down_revision = "20261025_employee_legajo_signatures"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE user_status ADD VALUE IF NOT EXISTS 'otp_session'")


def downgrade() -> None:
    # PostgreSQL enum values cannot be removed safely without recreating the type.
    pass
