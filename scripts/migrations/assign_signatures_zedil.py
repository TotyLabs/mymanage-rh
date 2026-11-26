#!/usr/bin/env python3
"""
Assign signatures to ZEDIL S.A. users using an explicit reviewed mapping.

This script:
- Reads signature files from storage/signatures/FIRMAS ZEDIL S.A./source
- Uses unique name matches for dry-run suggestions only
- Requires an explicit user_id-to-filename JSON mapping for execution
- Creates user_signatures records with the correct storage paths
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Optional

# Make project root importable
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text
import uuid


def normalize_name(value: Optional[str]) -> str:
    if not value:
        return ""
    s = str(value).strip().upper()
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = s.replace("FIRMA", "")
    for ext in [".JPG", ".JPEG", ".PNG", ".PDF", ".jpg", ".jpeg", ".png", ".pdf"]:
        s = s.replace(ext, "")
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def load_env() -> None:
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def assign_signatures(
    execute: bool = False,
    mapping_file: Optional[Path] = None,
) -> Dict[str, object]:
    if execute and mapping_file is None:
        raise ValueError("--execute requires a reviewed --mapping-file.")
    load_env()
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL not configured")

    engine = create_engine(db_url)
    
    # Load signature files
    base_signature_dir = ROOT / "storage" / "signatures" / "FIRMAS ZEDIL S.A."
    signature_dir = base_signature_dir / "source"
    if not signature_dir.exists():
        signature_dir = base_signature_dir
    if not signature_dir.exists():
        raise FileNotFoundError(f"Signature directory not found: {signature_dir}")
    
    resolved_signature_dir = signature_dir.resolve()
    signature_files = [
        path for path in signature_dir.iterdir()
        if path.is_file() and path.resolve().is_relative_to(resolved_signature_dir)
    ]
    files_by_name: Dict[str, list[Path]] = {}
    files_by_filename = {p.name: p for p in signature_files}
    for path in signature_files:
        files_by_name.setdefault(normalize_name(path.stem), []).append(path)
    
    with engine.connect() as conn:
        # Get organization ID
        org = conn.execute(
            text("select id, name from organizations where lower(name)=lower(:name)"),
            {"name": "ZEDIL S.A."},
        ).fetchone()
        
        if not org:
            raise RuntimeError("Organization ZEDIL S.A. not found")
        
        org_id = str(org.id)
        org_name = org.name
        
        # Find all users of ZEDIL with their employee info
        users = conn.execute(
            text("""
                select 
                    u.id as user_id,
                    u.email,
                    u.full_name,
                    e.first_name,
                    e.last_name
                from users u
                join employees e on e.id = u.employee_id
                where u.organization_id = :org_id
                order by u.email
            """),
            {"org_id": org_id},
        ).fetchall()
    
    summary = {
        "organization_id": org_id,
        "organization_name": org_name,
        "total_signature_files": len(signature_files),
        "total_users": len(users),
        "signatures_assigned": 0,
        "signatures_matched": 0,
        "errors": [],
    }

    users_by_name: Dict[str, list[str]] = {}
    for user in users:
        name = user.full_name or f"{user.first_name} {user.last_name or ''}".strip()
        users_by_name.setdefault(normalize_name(name), []).append(str(user.user_id))

    explicit_mapping = {}
    if execute:
        try:
            explicit_mapping = json.loads(Path(mapping_file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Unable to read signature mapping file: {exc}") from exc
        if not isinstance(explicit_mapping, dict) or not all(
            isinstance(user_id, str) and isinstance(filename, str)
            for user_id, filename in explicit_mapping.items()
        ):
            raise ValueError("Mapping must be a JSON object of user_id to signature filename.")
        known_user_ids = {str(user.user_id) for user in users}
        unknown_users = set(explicit_mapping) - known_user_ids
        if unknown_users:
            raise ValueError(f"Mapping contains user IDs outside the organization: {sorted(unknown_users)}")
        filenames = list(explicit_mapping.values())
        if len(filenames) != len(set(filenames)):
            raise ValueError("A signature filename cannot be assigned to more than one user.")
        unknown_files = set(filenames) - set(files_by_filename)
        if unknown_files:
            raise ValueError(f"Mapping contains unknown signature files: {sorted(unknown_files)}")
    
    rows = []
    assigned_signatures = set()
    
    for user in users:
        user_id = str(user.user_id)
        full_name = user.full_name or f"{user.first_name} {user.last_name or ''}".strip()
        normalized_name = normalize_name(full_name)
        
        if execute:
            filename = explicit_mapping.get(user_id)
            signature_file = files_by_filename.get(filename) if filename else None
        else:
            # Name matching is only a report suggestion and is suppressed on either-side ambiguity.
            user_ids = users_by_name.get(normalized_name, [])
            candidates = files_by_name.get(normalized_name, [])
            signature_file = candidates[0] if len(user_ids) == 1 and len(candidates) == 1 else None
        
        if signature_file:
            summary["signatures_matched"] += 1
            assigned_signatures.add(signature_file.name)
            
            # Build relative path for storage
            signature_path = f"signatures/FIRMAS ZEDIL S.A./source/{signature_file.name}"
            
            rows.append({
                "user_id": user_id,
                "email": user.email,
                "full_name": full_name,
                "signature_filename": signature_file.name,
                "signature_path": signature_path,
                "action": "ready",
            })
            
            # Execute assignment if requested
            if execute:
                try:
                    with engine.begin() as conn:
                        # Check if signature already exists
                        existing = conn.execute(
                            text("""
                                select id from user_signatures 
                                where user_id = :user_id
                            """),
                            {"user_id": user_id},
                        ).fetchone()
                        
                        if not existing:
                            # Create new signature record
                            sig_id = str(uuid.uuid4())
                            conn.execute(
                                text("""
                                    insert into user_signatures (id, user_id, signature_path, is_active)
                                    values (:id, :user_id, :path, true)
                                """),
                                {
                                    "id": sig_id,
                                    "user_id": user_id,
                                    "path": signature_path,
                                },
                            )
                            summary["signatures_assigned"] += 1
                            rows[-1]["action"] = "completed"
                        else:
                            rows[-1]["action"] = "already_exists"
                        
                except Exception as exc:
                    error_msg = str(exc)[:100]
                    summary["errors"].append({"user_id": user_id, "error": error_msg})
                    rows[-1]["action"] = "error"
        else:
            rows.append({
                "user_id": user_id,
                "email": user.email,
                "full_name": full_name,
                "signature_filename": None,
                "signature_path": None,
                "action": "no_match",
            })
    
    # Count orphan signatures (firmas que no se asignaron a nadie)
    orphan_signatures = [p.name for p in signature_files if p.name not in assigned_signatures]
    summary["orphan_signatures"] = len(orphan_signatures)
    summary["orphan_signature_files"] = orphan_signatures[:10]  # Show first 10
    
    return {
        "summary": summary,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assign signature files to ZEDIL S.A. users"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Create user_signatures records using an explicitly reviewed mapping",
    )
    parser.add_argument(
        "--mapping-file",
        type=Path,
        help="JSON object mapping exact user IDs to exact signature filenames",
    )
    parser.add_argument(
        "--json-out",
        default="scripts/migrations/assign_signatures_zedil.json",
    )
    args = parser.parse_args()

    result = assign_signatures(execute=args.execute, mapping_file=args.mapping_file)
    
    output_path = ROOT / args.json_out
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    
    print(f"Wrote result to {output_path}")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
