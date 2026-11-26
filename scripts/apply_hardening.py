import os
import sys
from sqlalchemy import text
from dotenv import load_dotenv

# Load .env
load_dotenv()

# Add root to sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from payroll_core import SessionLocal, logger

def apply_sql_hardening():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    sql_files = [
        ("harden_db_triggers.sql", "DB hardening triggers"),
        ("setup_rls.sql", "Row-Level Security (RLS) policies"),
        ("setup_immutability.sql", "Immutability and Soft-Delete policies"),
        ("setup_views.sql", "Unified Views"),
    ]
    contents = []
    for filename, description in sql_files:
        path = os.path.join(script_dir, filename)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Required hardening SQL file is missing: {path}")
        with open(path, "r", encoding="utf-8") as sql_file:
            contents.append((description, sql_file.read()))

    db = SessionLocal()
    try:
        for description, sql in contents:
            print(f"Applying {description}...")
            db.execute(text(sql))
        
        db.commit()
        print("Hardening measures applied successfully.")
    except Exception as e:
        db.rollback()
        print(f"Failed to apply triggers: {e}")
        logger.error(f"hardening.apply_failed: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    try:
        apply_sql_hardening()
    except Exception as exc:
        raise SystemExit(f"Hardening application failed: {exc}") from exc
