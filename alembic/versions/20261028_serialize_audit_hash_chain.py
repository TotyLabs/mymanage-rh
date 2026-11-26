"""Serialize audit hash-chain inserts.

Revision ID: 20261028_serialize_audit_hash_chain
Revises: 20261027_hash_otp_signature_tokens
"""

from alembic import op


revision = "20261028_serialize_audit_hash_chain"
down_revision = "20261027_hash_otp_signature_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION audit_log_hasher_func() RETURNS trigger AS $$
        DECLARE
            prev_hash TEXT;
        BEGIN
            PERFORM pg_advisory_xact_lock(9137812, 1);
            SELECT chain_hash INTO prev_hash FROM audit_log ORDER BY id DESC LIMIT 1;
            IF prev_hash IS NULL THEN
                prev_hash := 'GENESIS';
            END IF;
            NEW.previous_hash := prev_hash;
            NEW.chain_hash := encode(digest(NEW.data::text || prev_hash, 'sha256'), 'hex');
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)


def downgrade() -> None:
    raise RuntimeError("The audit hash-chain lock must not be removed without a safe replacement.")
