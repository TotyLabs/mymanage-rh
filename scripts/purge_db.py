import os
import argparse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from dotenv import load_dotenv

load_dotenv()

TABLES_TO_PURGE = [
    "verification_codes",
    "user_sessions",
    "password_reset_tokens",
    "user_signatures",
    "signing_logs",
    "signature_evidence",
    "signature_requests",
    "signature_events",
    "receipt_seals",
    "email_events",
    "webhook_outbox",
    "file_encryption_metadata",
    "audit_log",
    "receipts",
    "payroll_receipts",
    "payroll_batches",
    "employee_extra_data",
    "import_job_rows",
    "import_jobs",
    "notifications",
    "company_signers",
    "registration_keys",
    "users",
    "employees",
    "organizations"
]

def purge(execute: bool, confirmed_database: str | None) -> None:
    database_url = os.getenv("PURGE_DATABASE_URL")
    if not database_url:
        raise RuntimeError("Set PURGE_DATABASE_URL explicitly; DATABASE_URL is intentionally not accepted.")
    if os.getenv("PRODUCTION", "").lower() in {"1", "true", "yes"}:
        raise RuntimeError("Database purge is disabled when PRODUCTION is enabled.")

    parsed_url = make_url(database_url)
    database_name = parsed_url.database
    if not database_name or "test" not in database_name.lower():
        raise RuntimeError("Purge is restricted to databases whose name contains 'test'.")
    if parsed_url.host and parsed_url.host.lower() not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Purge is restricted to a local database host.")
    if execute and confirmed_database != database_name:
        raise RuntimeError("Pass --confirm-database with the exact test database name to execute.")

    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            print(f"Database target: {database_name}")
            for table in TABLES_TO_PURGE:
                count = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                if execute:
                    result = conn.execute(text(f"DELETE FROM {table}"))
                    print(f"{table}: deleted {result.rowcount} rows.")
                else:
                    print(f"{table}: {count} rows would be deleted.")
            if execute:
                conn.commit()
                print("Database purge committed.")
            else:
                conn.rollback()
                print("Dry run only; no rows were changed.")
    finally:
        engine.dispose()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Safely purge an explicitly selected test database.")
    parser.add_argument("--execute", action="store_true", help="Commit deletion (dry-run is the default).")
    parser.add_argument("--confirm-database", help="Exact database name required with --execute.")
    args = parser.parse_args()
    try:
        purge(args.execute, args.confirm_database)
    except Exception as exc:
        raise SystemExit(f"Database purge refused or failed: {exc}") from exc
