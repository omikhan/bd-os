"""Companies, executives and evidence, with deduplication and no-fabrication rules."""
from __future__ import annotations

from bdos import config
from bdos.db.connection import Database, DuplicateError, utcnow
from bdos.services import normalize as n


# ---- companies -------------------------------------------------------------
def find_company_duplicate(db: Database, name: str, domain: str | None = None) -> dict | None:
    key = n.company_key(name)
    row = db.one("SELECT * FROM companies WHERE company_key = ? AND archived_at IS NULL", (key,))
    if row:
        return row
    dom = n.normalize_domain(domain)
    if dom:
        return db.one("SELECT * FROM companies WHERE domain = ? AND archived_at IS NULL", (dom,))
    return None


def create_company(db: Database, name: str, *, domain: str | None = None, website: str | None = None,
                   industry: str | None = None, city: str | None = None, ownership: str | None = None,
                   size_band: str | None = None, legal_name: str | None = None,
                   notes: str | None = None) -> int:
    if not name or not name.strip():
        raise ValueError("Company name is required")
    if website and not n.is_http_url(website):
        raise ValueError("Website must be an http(s) URL")
    domain = n.normalize_domain(domain or website)
    dup = find_company_duplicate(db, name, domain)
    if dup:
        raise DuplicateError(f"Company already exists: {dup['name']} (id {dup['id']})", dup["id"])
    return db.insert("companies", {
        "name": name.strip(), "company_key": n.company_key(name), "legal_name": legal_name,
        "domain": domain, "website": website, "industry": industry, "city": city,
        "ownership": ownership, "size_band": size_band, "notes": notes,
    })


def update_company(db: Database, company_id: int, **changes) -> dict:
    if "name" in changes:
        changes["company_key"] = n.company_key(changes["name"])
    if "domain" in changes or "website" in changes:
        changes["domain"] = n.normalize_domain(changes.get("domain") or changes.get("website"))
    return db.update("companies", company_id, changes)


def list_companies(db: Database, city: str | None = None, industry: str | None = None,
                   tier: str | None = None, search: str | None = None) -> list[dict]:
    sql = "SELECT * FROM companies WHERE archived_at IS NULL"
    params: list = []
    if city:
        sql += " AND city = ?"; params.append(city)
    if industry:
        sql += " AND industry = ?"; params.append(industry)
    if tier:
        sql += " AND tier = ?"; params.append(tier)
    if search:
        sql += " AND (name LIKE ? OR notes LIKE ?)"; params += [f"%{search}%", f"%{search}%"]
    sql += " ORDER BY COALESCE(score, -1) DESC, name"
    return db.query(sql, params)


# ---- executives ------------------------------------------------------------
def find_executive_duplicate(db: Database, company_id: int, full_name: str,
                             linkedin_url: str | None = None, email: str | None = None) -> dict | None:
    if linkedin_url:
        row = db.one("SELECT * FROM executives WHERE linkedin_url = ?", (n.normalize_linkedin(linkedin_url),))
        if row:
            return row
    if email:
        row = db.one("SELECT * FROM executives WHERE email = ?", (n.normalize_email(email),))
        if row:
            return row
    return db.one("SELECT * FROM executives WHERE company_id = ? AND name_key = ?",
                  (company_id, n.name_key(full_name)))


def create_executive(db: Database, company_id: int, full_name: str, title: str, source_url: str, *,
                     function: str | None = None, seniority: str | None = None, city: str | None = None,
                     linkedin_url: str | None = None, email: str | None = None,
                     email_status: str = "unknown", relationship: str = "cold",
                     notes: str | None = None, source_type: str = "other") -> int:
    """Create an executive. A public source URL proving name and title is mandatory.

    The source becomes a confirmed 'leadership' evidence item, so every person in
    the database is traceable to where they were found.
    """
    if not full_name.strip() or not title.strip():
        raise ValueError("Name and title are required")
    if not n.is_http_url(source_url):
        raise ValueError("A source URL (http/https) showing this person's name and title is required")
    if db.get("companies", company_id) is None:
        raise KeyError(f"Company {company_id} not found")
    li = n.normalize_linkedin(linkedin_url)
    em = n.normalize_email(email)
    dup = find_executive_duplicate(db, company_id, full_name, li, em)
    if dup:
        raise DuplicateError(f"Executive already exists: {dup['full_name']} (id {dup['id']})", dup["id"])
    exec_id = db.insert("executives", {
        "company_id": company_id, "full_name": full_name.strip(), "name_key": n.name_key(full_name),
        "title": title.strip(), "function": function, "seniority": seniority, "city": city,
        "linkedin_url": li, "email": em, "email_status": email_status, "relationship": relationship,
        "verified": 1, "source_url": source_url.strip(), "notes": notes,
    })
    add_evidence(db, "executive", exec_id, f"{full_name.strip()} holds the role {title.strip()}",
                 source_url, category="leadership", source_type=source_type, status="confirmed")
    return exec_id


def update_executive(db: Database, executive_id: int, **changes) -> dict:
    if "linkedin_url" in changes:
        changes["linkedin_url"] = n.normalize_linkedin(changes["linkedin_url"])
    if "email" in changes:
        changes["email"] = n.normalize_email(changes["email"])
    if "full_name" in changes:
        changes["name_key"] = n.name_key(changes["full_name"])
    return db.update("executives", executive_id, changes)


def list_executives(db: Database, company_id: int | None = None) -> list[dict]:
    sql = ("SELECT e.*, c.name AS company_name, c.city AS company_city, c.tier AS company_tier "
           "FROM executives e JOIN companies c ON c.id = e.company_id WHERE e.archived_at IS NULL")
    params: list = []
    if company_id:
        sql += " AND e.company_id = ?"; params.append(company_id)
    return db.query(sql + " ORDER BY c.name, e.full_name", params)


# ---- evidence --------------------------------------------------------------
def add_evidence(db: Database, entity_type: str, entity_id: int, claim: str, source_url: str, *,
                 category: str = "general", source_type: str | None = None,
                 published_date: str | None = None, confidence: str = "medium",
                 status: str = "confirmed", origin: str = "manual") -> int:
    if not claim or not claim.strip():
        raise ValueError("Evidence claim is required")
    if not n.is_http_url(source_url):
        raise ValueError("Evidence needs a source URL (http/https)")
    if category not in config.EVIDENCE_CATEGORIES:
        raise ValueError(f"Unknown evidence category {category}")
    if status not in {"suggested", "confirmed", "rejected"}:
        raise ValueError("Invalid evidence status")
    return db.insert("evidence", {
        "entity_type": entity_type, "entity_id": entity_id, "claim": claim.strip(),
        "claim_hash": n.text_hash(claim.lower()), "category": category,
        "source_url": source_url.strip(), "source_type": source_type,
        "published_date": published_date, "captured_at": utcnow(), "confidence": confidence,
        "status": status, "origin": origin,
    })


def set_evidence_status(db: Database, evidence_id: int, status: str) -> dict:
    if status not in {"suggested", "confirmed", "rejected"}:
        raise ValueError("Invalid evidence status")
    return db.update("evidence", evidence_id, {"status": status}, action=f"evidence_{status}")


def company_evidence(db: Database, company_id: int, status: str | None = "confirmed") -> list[dict]:
    """Evidence about the company itself plus about its executives."""
    sql = ("SELECT * FROM evidence WHERE archived_at IS NULL AND ((entity_type='company' AND entity_id=?) "
           "OR (entity_type='executive' AND entity_id IN (SELECT id FROM executives WHERE company_id=?)))")
    params: list = [company_id, company_id]
    if status:
        sql += " AND status = ?"; params.append(status)
    return db.query(sql + " ORDER BY COALESCE(published_date, captured_at) DESC", params)


# ---- dedup review and merge -----------------------------------------------
def near_duplicate_companies(db: Database, threshold: float = 0.9) -> list[tuple[dict, dict, float]]:
    rows = db.query("SELECT id, name, company_key, city FROM companies WHERE archived_at IS NULL")
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            s = n.similarity(a["company_key"], b["company_key"])
            if s >= threshold:
                out.append((a, b, round(s, 3)))
    return out


def near_duplicate_executives(db: Database, threshold: float = 0.9) -> list[tuple[dict, dict, float]]:
    rows = db.query("SELECT e.id, e.full_name, e.name_key, e.company_id, c.name AS company_name "
                    "FROM executives e JOIN companies c ON c.id=e.company_id WHERE e.archived_at IS NULL")
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            s = n.similarity(a["name_key"], b["name_key"])
            if s >= threshold and (a["company_id"] == b["company_id"] or s >= 0.97):
                out.append((a, b, round(s, 3)))
    return out


def merge_companies(db: Database, keep_id: int, drop_id: int) -> None:
    if keep_id == drop_id:
        raise ValueError("Cannot merge a company into itself")
    for table, col in [("executives", "company_id"), ("interactions", "company_id"),
                       ("opportunities", "company_id")]:
        db.conn.execute(f"UPDATE {table} SET {col}=? WHERE {col}=?", (keep_id, drop_id))
    db.conn.execute("UPDATE evidence SET entity_id=? WHERE entity_type='company' AND entity_id=?",
                    (keep_id, drop_id))
    db.conn.commit()
    db.archive("companies", drop_id)
    db.log("merge", "companies", keep_id, {"merged_from": drop_id})


def merge_executives(db: Database, keep_id: int, drop_id: int) -> None:
    if keep_id == drop_id:
        raise ValueError("Cannot merge an executive into itself")
    for table, col in [("outreach", "executive_id"), ("interactions", "executive_id"),
                       ("followups", "executive_id"), ("meetings", "executive_id"),
                       ("opportunities", "primary_executive_id")]:
        db.conn.execute(f"UPDATE {table} SET {col}=? WHERE {col}=?", (keep_id, drop_id))
    db.conn.execute("UPDATE evidence SET entity_id=? WHERE entity_type='executive' AND entity_id=?",
                    (keep_id, drop_id))
    db.conn.commit()
    db.archive("executives", drop_id)
    db.log("merge", "executives", keep_id, {"merged_from": drop_id})
