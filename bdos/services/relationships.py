"""Interactions, meetings, opportunities, proposals and campaigns."""
from __future__ import annotations

from datetime import date, datetime

from bdos.db.connection import Database, DuplicateError
from bdos.services.normalize import text_hash, title_key

OPP_TYPES = ["job", "consulting", "reqify_partner"]
OPP_STAGES = ["identified", "engaged", "discovery", "proposal", "negotiation", "won", "lost", "parked"]
OBJECTIVES = ["job", "consulting", "reqify"]


# ---- campaigns ---------------------------------------------------------------
def create_campaign(db: Database, name: str, objective: str, *, target_cities: str = "",
                    target_industries: str = "", start_date: str | None = None,
                    end_date: str | None = None, notes: str | None = None) -> int:
    if objective not in OBJECTIVES:
        raise ValueError(f"objective must be one of {OBJECTIVES}")
    return db.insert("campaigns", {"name": name.strip(), "objective": objective,
                                   "target_cities": target_cities, "target_industries": target_industries,
                                   "start_date": start_date, "end_date": end_date, "notes": notes})


# ---- interactions ------------------------------------------------------------
def log_interaction(db: Database, executive_id: int, channel: str, direction: str, summary: str, *,
                    occurred_at: str | None = None, outcome: str | None = None,
                    sentiment: str | None = None) -> int:
    ex = db.get("executives", executive_id)
    if ex is None:
        raise KeyError("Executive not found")
    if direction not in {"inbound", "outbound"}:
        raise ValueError("direction must be inbound or outbound")
    return db.insert("interactions", {
        "executive_id": executive_id, "company_id": ex["company_id"], "channel": channel,
        "direction": direction, "occurred_at": occurred_at or date.today().isoformat(),
        "summary": summary, "summary_hash": text_hash(summary), "outcome": outcome,
        "sentiment": sentiment,
    })


def timeline(db: Database, executive_id: int | None = None, company_id: int | None = None) -> list[dict]:
    if executive_id:
        where, p = "i.executive_id=?", (executive_id,)
    elif company_id:
        where, p = "i.company_id=?", (company_id,)
    else:
        raise ValueError("executive_id or company_id required")
    return db.query(
        f"SELECT i.*, e.full_name FROM interactions i LEFT JOIN executives e ON e.id=i.executive_id "
        f"WHERE {where} AND i.archived_at IS NULL ORDER BY i.occurred_at DESC, i.id DESC", p)


# ---- meetings ----------------------------------------------------------------
def schedule_meeting(db: Database, executive_id: int, scheduled_at: str, *, location: str | None = None,
                     agenda: str | None = None, opportunity_id: int | None = None) -> int:
    datetime.fromisoformat(scheduled_at)  # validate
    return db.insert("meetings", {"executive_id": executive_id, "scheduled_at": scheduled_at,
                                  "location": location, "agenda": agenda,
                                  "opportunity_id": opportunity_id})


def record_meeting_outcome(db: Database, meeting_id: int, notes: str, outcome: str) -> dict:
    m = db.get("meetings", meeting_id)
    db.insert("interactions", {
        "executive_id": m["executive_id"],
        "company_id": db.scalar("SELECT company_id FROM executives WHERE id=?", (m["executive_id"],)),
        "channel": "meeting", "direction": "outbound", "occurred_at": m["scheduled_at"][:10],
        "summary": notes, "summary_hash": text_hash(notes), "outcome": outcome,
    })
    return db.update("meetings", meeting_id, {"notes": notes, "outcome": outcome, "status": "held"},
                     action="meeting_held")


def upcoming_meetings(db: Database, from_date: date | None = None) -> list[dict]:
    d = (from_date or date.today()).isoformat()
    return db.query(
        "SELECT m.*, e.full_name, e.title, c.name AS company_name FROM meetings m "
        "JOIN executives e ON e.id=m.executive_id JOIN companies c ON c.id=e.company_id "
        "WHERE m.status='scheduled' AND substr(m.scheduled_at,1,10)>=? ORDER BY m.scheduled_at", (d,))


# ---- opportunities and proposals --------------------------------------------
def create_opportunity(db: Database, company_id: int, type_: str, title: str, *,
                       primary_executive_id: int | None = None, stage: str = "identified",
                       value_pkr: int | None = None, probability: int | None = None,
                       next_step: str | None = None, next_step_date: str | None = None,
                       source_evidence_id: int | None = None, notes: str | None = None) -> int:
    if type_ not in OPP_TYPES:
        raise ValueError(f"type must be one of {OPP_TYPES}")
    if stage not in OPP_STAGES:
        raise ValueError(f"stage must be one of {OPP_STAGES}")
    if probability is not None and not 0 <= probability <= 100:
        raise ValueError("probability must be 0-100")
    return db.insert("opportunities", {
        "company_id": company_id, "primary_executive_id": primary_executive_id, "type": type_,
        "title": title.strip(), "title_key": title_key(title), "stage": stage, "value_pkr": value_pkr,
        "probability": probability, "next_step": next_step, "next_step_date": next_step_date,
        "source_evidence_id": source_evidence_id, "notes": notes,
    })


def move_stage(db: Database, opportunity_id: int, stage: str) -> dict:
    if stage not in OPP_STAGES:
        raise ValueError(f"stage must be one of {OPP_STAGES}")
    return db.update("opportunities", opportunity_id, {"stage": stage}, action="stage_change")


def pipeline(db: Database, type_: str | None = None) -> list[dict]:
    sql = ("SELECT o.*, c.name AS company_name, e.full_name AS contact FROM opportunities o "
           "JOIN companies c ON c.id=o.company_id LEFT JOIN executives e ON e.id=o.primary_executive_id "
           "WHERE o.archived_at IS NULL")
    p: list = []
    if type_:
        sql += " AND o.type=?"; p.append(type_)
    return db.query(sql + " ORDER BY o.updated_at DESC", p)


def create_proposal(db: Database, opportunity_id: int, title: str, *, scope: str | None = None,
                    fee_pkr: int | None = None) -> int:
    v = (db.scalar("SELECT MAX(version) FROM proposals WHERE opportunity_id=?", (opportunity_id,)) or 0) + 1
    pid = db.insert("proposals", {"opportunity_id": opportunity_id, "version": v, "title": title,
                                  "scope": scope, "fee_pkr": fee_pkr})
    opp = db.get("opportunities", opportunity_id)
    if OPP_STAGES.index(opp["stage"]) < OPP_STAGES.index("proposal"):
        move_stage(db, opportunity_id, "proposal")
    return pid


def set_proposal_status(db: Database, proposal_id: int, status: str) -> dict:
    if status not in {"draft", "sent", "accepted", "declined"}:
        raise ValueError("invalid proposal status")
    changes: dict = {"status": status}
    today = date.today().isoformat()
    if status == "sent":
        changes["sent_at"] = today
    if status in {"accepted", "declined"}:
        changes["decided_at"] = today
        p = db.get("proposals", proposal_id)
        move_stage(db, p["opportunity_id"], "won" if status == "accepted" else "lost")
    return db.update("proposals", proposal_id, changes, action=f"proposal_{status}")
