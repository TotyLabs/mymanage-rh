import os, hashlib
from sqlalchemy import create_engine, text
from dotenv import load_dotenv
load_dotenv()
engine = create_engine(os.getenv("DATABASE_URL"))
token = os.getenv("DEBUG_SIGNATURE_TOKEN")
if not token:
    raise SystemExit("Set DEBUG_SIGNATURE_TOKEN to inspect a specific signature request.")
h = hashlib.sha256(token.encode()).hexdigest()
with engine.connect() as conn:
    r = conn.execute(text("SELECT sr.status as sr_s, r.status as r_s FROM signature_requests sr JOIN payroll_receipts r ON sr.receipt_id = r.id WHERE sr.token_hash = :h"), {"h": h}).fetchone()
    if r: print(f"SR:{r.sr_s}|R:{r.r_s}")
    else: print("NOTFOUND")
