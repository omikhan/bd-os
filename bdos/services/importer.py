"""CSV import for companies and executives, with dedup reporting."""
from __future__ import annotations

import csv
import io

from bdos.db.connection import Database, DuplicateError
from bdos.services import prospects

COMPANY_COLUMNS = ["name", "website", "industry", "city", "ownership", "size_band", "notes",
                   "evidence_claim", "evidence_url", "evidence_category"]
EXECUTIVE_COLUMNS = ["company_name", "full_name", "title", "function", "source_url", "linkedin_url",
                     "email", "relationship", "notes"]


def import_companies(db: Database, text: str) -> dict:
    created, dupes, errors = 0, [], []
    for i, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        try:
            cid = prospects.create_company(
                db, row["name"], website=row.get("website") or None, industry=row.get("industry") or None,
                city=row.get("city") or None, ownership=row.get("ownership") or None,
                size_band=row.get("size_band") or None, notes=row.get("notes") or None)
            created += 1
            if row.get("evidence_claim") and row.get("evidence_url"):
                prospects.add_evidence(db, "company", cid, row["evidence_claim"], row["evidence_url"],
                                       category=row.get("evidence_category") or "general")
        except DuplicateError as e:
            dupes.append(f"row {i}: {e}")
        except (ValueError, KeyError) as e:
            errors.append(f"row {i}: {e}")
    return {"created": created, "duplicates": dupes, "errors": errors}


def import_executives(db: Database, text: str) -> dict:
    created, dupes, errors = 0, [], []
    for i, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        try:
            comp = prospects.find_company_duplicate(db, row["company_name"])
            if not comp:
                raise ValueError(f"company '{row['company_name']}' not found; import it first")
            prospects.create_executive(
                db, comp["id"], row["full_name"], row["title"], row.get("source_url") or "",
                function=row.get("function") or None, linkedin_url=row.get("linkedin_url") or None,
                email=row.get("email") or None, relationship=row.get("relationship") or "cold",
                notes=row.get("notes") or None)
            created += 1
        except DuplicateError as e:
            dupes.append(f"row {i}: {e}")
        except (ValueError, KeyError) as e:
            errors.append(f"row {i}: {e}")
    return {"created": created, "duplicates": dupes, "errors": errors}
