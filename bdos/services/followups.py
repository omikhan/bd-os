"""Follow-up scheduling and reminders."""
from __future__ import annotations

from datetime import date, timedelta

from bdos import config
from bdos.db.connection import Database, utcnow


def add_business_days(start: date, days: int) -> date:
    """Add business days, treating Saturday and Sunday as the weekend (Pakistan)."""
    d = start
    added = 0
    while added < days:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d


def schedule_after_send(db: Database, executive_id: int, outreach_id: int, sent_on: date,
                        touch_number: int) -> list[int]:
    """Create the next follow-up, or pause the contact after the max touches."""
    unreplied = db.scalar(
        "SELECT COUNT(*) FROM outreach WHERE executive_id=? AND status='sent'", (executive_id,))
    if unreplied >= config.MAX_TOUCHES_WITHOUT_REPLY:
        until = (sent_on + timedelta(days=config.PAUSE_DAYS_AFTER_MAX_TOUCHES)).isoformat()
        db.update("executives", executive_id, {"paused_until": until}, action="pause_after_max_touches")
        return []
    offsets = config.FOLLOWUP_OFFSETS_BUSINESS_DAYS
    idx = min(touch_number - 1, len(offsets) - 1)
    due = add_business_days(sent_on, offsets[idx])
    existing = db.one("SELECT id FROM followups WHERE outreach_id=? AND status='open'", (outreach_id,))
    if existing:
        return [existing["id"]]
    fid = db.insert("followups", {
        "executive_id": executive_id, "outreach_id": outreach_id, "due_date": due.isoformat(),
        "action": f"Follow up (touch {touch_number + 1}) if no reply",
    })
    return [fid]


def add_followup(db: Database, due_date: date, action: str, *, executive_id: int | None = None,
                 opportunity_id: int | None = None) -> int:
    return db.insert("followups", {"executive_id": executive_id, "opportunity_id": opportunity_id,
                                   "due_date": due_date.isoformat(), "action": action})


def complete(db: Database, followup_id: int, status: str = "done") -> dict:
    if status not in {"done", "skipped"}:
        raise ValueError("status must be done or skipped")
    return db.update("followups", followup_id, {"status": status, "completed_at": utcnow()},
                     action=f"followup_{status}")


def due(db: Database, on: date | None = None) -> list[dict]:
    on = on or date.today()
    return db.query(
        "SELECT f.*, e.full_name, e.title, e.linkedin_url, c.name AS company_name "
        "FROM followups f LEFT JOIN executives e ON e.id=f.executive_id "
        "LEFT JOIN companies c ON c.id=e.company_id "
        "WHERE f.status='open' AND f.archived_at IS NULL AND f.due_date<=? ORDER BY f.due_date",
        (on.isoformat(),))


def upcoming(db: Database, days: int = 7, on: date | None = None) -> list[dict]:
    on = on or date.today()
    return db.query(
        "SELECT f.*, e.full_name, c.name AS company_name FROM followups f "
        "LEFT JOIN executives e ON e.id=f.executive_id LEFT JOIN companies c ON c.id=e.company_id "
        "WHERE f.status='open' AND f.due_date>? AND f.due_date<=? ORDER BY f.due_date",
        (on.isoformat(), (on + timedelta(days=days)).isoformat()))
