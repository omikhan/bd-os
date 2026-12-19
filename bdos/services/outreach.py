"""Outreach drafts and the human approval queue.

State machine:
    pending  -> approved | rejected
    approved -> sent | pending (if edited)
    sent     -> replied
    rejected -> (terminal; a new draft can be created)

A draft can only be marked sent when its current text hash equals the hash
recorded at approval, so an edited message can never go out unreviewed.
"""
from __future__ import annotations

import json
from datetime import date

from bdos import config
from bdos.db.connection import Database, DuplicateError, utcnow
from bdos.services import followups as fu
from bdos.services.compliance import check_draft
from bdos.services.normalize import text_hash

CHANNELS = ["linkedin_note", "linkedin_message", "email"]
PURPOSES = ["intro", "follow_up", "meeting_request", "thank_you"]


class ApprovalError(RuntimeError):
    pass


def dedup_key(executive_id: int, channel: str, purpose: str, touch_number: int) -> str:
    return f"{executive_id}|{channel}|{purpose}|{touch_number}"


def _objective(db: Database, campaign_id: int | None) -> str | None:
    if not campaign_id:
        return None
    c = db.get("campaigns", campaign_id)
    return c["objective"] if c else None


def next_touch_number(db: Database, executive_id: int) -> int:
    sent = db.scalar("SELECT COUNT(*) FROM outreach WHERE executive_id=? AND status IN ('sent','replied')",
                     (executive_id,))
    return int(sent or 0) + 1


def create_draft(db: Database, executive_id: int, channel: str, body: str, *, subject: str | None = None,
                 purpose: str = "intro", campaign_id: int | None = None, touch_number: int | None = None,
                 evidence_ids: list[int] | None = None, generated_by: str = "manual") -> int:
    if channel not in CHANNELS:
        raise ValueError(f"Unknown channel {channel}")
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown purpose {purpose}")
    ex = db.get("executives", executive_id)
    if ex is None:
        raise KeyError(f"Executive {executive_id} not found")
    if ex["do_not_contact"]:
        raise ApprovalError("Executive is marked do-not-contact")
    if ex["paused_until"] and ex["paused_until"] > date.today().isoformat():
        raise ApprovalError(f"Executive is paused until {ex['paused_until']}")
    touch = touch_number or next_touch_number(db, executive_id)
    key = dedup_key(executive_id, channel, purpose, touch)
    existing = db.one("SELECT id, status FROM outreach WHERE dedup_key=? AND status<>'rejected' "
                      "AND archived_at IS NULL", (key,))
    if existing:
        raise DuplicateError(f"An outreach for this contact, channel, purpose and touch already exists "
                             f"(id {existing['id']}, {existing['status']})", existing["id"])
    comp = check_draft(body, subject=subject, channel=channel, touch_number=touch,
                       objective=_objective(db, campaign_id), executive=ex, evidence_ids=evidence_ids)
    return db.insert("outreach", {
        "executive_id": executive_id, "campaign_id": campaign_id, "channel": channel,
        "purpose": purpose, "touch_number": touch, "subject": subject, "body": body,
        "char_count": len(body), "evidence_ids": json.dumps(evidence_ids or []),
        "compliance_json": json.dumps(comp), "status": "pending", "dedup_key": key,
        "generated_by": generated_by,
    })


def recheck(db: Database, outreach_id: int) -> dict:
    o = db.get("outreach", outreach_id)
    ex = db.get("executives", o["executive_id"])
    return check_draft(o["body"], subject=o["subject"], channel=o["channel"],
                       touch_number=o["touch_number"], objective=_objective(db, o["campaign_id"]),
                       executive=ex, evidence_ids=json.loads(o["evidence_ids"] or "[]"))


def edit_draft(db: Database, outreach_id: int, body: str, subject: str | None = None) -> dict:
    o = db.get("outreach", outreach_id)
    if o["status"] not in {"pending", "approved"}:
        raise ApprovalError(f"Cannot edit an outreach in status {o['status']}")
    changes = {"body": body, "subject": subject, "char_count": len(body), "status": "pending",
               "approved_text_hash": None, "approved_at": None}
    db.update("outreach", outreach_id, changes, action="edit_draft")
    comp = recheck(db, outreach_id)
    return db.update("outreach", outreach_id, {"compliance_json": json.dumps(comp)}, action="recheck")


def approve(db: Database, outreach_id: int, reviewer: str | None = None, *,
            edited_body: str | None = None, edited_subject: str | None = None) -> dict:
    o = db.get("outreach", outreach_id)
    if o["status"] != "pending":
        raise ApprovalError(f"Only pending drafts can be approved (status is {o['status']})")
    decision = "approved"
    if edited_body is not None and (edited_body != o["body"] or edited_subject != o["subject"]):
        edit_draft(db, outreach_id, edited_body, edited_subject if edited_subject is not None else o["subject"])
        o = db.get("outreach", outreach_id)
        decision = "edited_approved"
    comp = recheck(db, outreach_id)
    if not comp["ok"]:
        db.update("outreach", outreach_id, {"compliance_json": json.dumps(comp)}, action="recheck")
        raise ApprovalError("Draft fails compliance checks: " + "; ".join(comp["errors"]))
    h = text_hash(o["subject"], o["body"])
    now = utcnow()
    db.insert("approvals", {"outreach_id": outreach_id, "decision": decision,
                            "reviewer": reviewer or db.actor, "text_hash": h, "decided_at": now})
    return db.update("outreach", outreach_id, {"status": "approved", "approved_text_hash": h,
                                               "approved_at": now}, action="approve")


def reject(db: Database, outreach_id: int, reason: str, reviewer: str | None = None) -> dict:
    o = db.get("outreach", outreach_id)
    if o["status"] not in {"pending", "approved"}:
        raise ApprovalError(f"Cannot reject an outreach in status {o['status']}")
    db.insert("approvals", {"outreach_id": outreach_id, "decision": "rejected",
                            "reviewer": reviewer or db.actor, "reason": reason,
                            "text_hash": text_hash(o["subject"], o["body"]), "decided_at": utcnow()})
    return db.update("outreach", outreach_id, {"status": "rejected"}, action="reject")


def mark_sent(db: Database, outreach_id: int, sent_on: date | None = None) -> dict:
    """Record that Omair sent an approved message himself (LinkedIn or email).

    Raises if the message is not approved or its text changed since approval.
    """
    o = db.get("outreach", outreach_id)
    if o["status"] != "approved":
        raise ApprovalError("Only approved outreach can be marked sent")
    if text_hash(o["subject"], o["body"]) != o["approved_text_hash"]:
        raise ApprovalError("Text changed since approval; re-approve before sending")
    sent_on = sent_on or date.today()
    ex = db.get("executives", o["executive_id"])
    updated = db.update("outreach", outreach_id, {"status": "sent", "sent_at": sent_on.isoformat()},
                        action="mark_sent")
    channel = "linkedin" if o["channel"].startswith("linkedin") else "email"
    db.insert("interactions", {
        "executive_id": ex["id"], "company_id": ex["company_id"], "outreach_id": outreach_id,
        "channel": channel, "direction": "outbound", "occurred_at": sent_on.isoformat(),
        "summary": f"{o['purpose']} via {o['channel']} (touch {o['touch_number']})",
        "summary_hash": text_hash(o["body"]), "outcome": "sent",
    })
    # Close follow-ups that this send fulfils, then schedule the next ones.
    for f in db.query("SELECT id FROM followups WHERE executive_id=? AND status='open' AND due_date<=?",
                      (ex["id"], sent_on.isoformat())):
        db.update("followups", f["id"], {"status": "done", "completed_at": utcnow()}, action="followup_done")
    fu.schedule_after_send(db, ex["id"], outreach_id, sent_on, o["touch_number"])
    return updated


def mark_replied(db: Database, outreach_id: int, summary: str, sentiment: str = "neutral",
                 replied_on: date | None = None) -> dict:
    o = db.get("outreach", outreach_id)
    if o["status"] != "sent":
        raise ApprovalError("Only sent outreach can be marked replied")
    replied_on = replied_on or date.today()
    ex = db.get("executives", o["executive_id"])
    db.insert("interactions", {
        "executive_id": ex["id"], "company_id": ex["company_id"], "outreach_id": outreach_id,
        "channel": "linkedin" if o["channel"].startswith("linkedin") else "email",
        "direction": "inbound", "occurred_at": replied_on.isoformat(), "summary": summary,
        "summary_hash": text_hash(summary), "outcome": "replied", "sentiment": sentiment,
    })
    for f in db.query("SELECT id FROM followups WHERE executive_id=? AND status='open'", (ex["id"],)):
        db.update("followups", f["id"], {"status": "skipped", "completed_at": utcnow()},
                  action="followup_closed_by_reply")
    if ex["paused_until"]:
        db.update("executives", ex["id"], {"paused_until": None}, action="unpause")
    return db.update("outreach", outreach_id, {"status": "replied"}, action="mark_replied")


def approval_queue(db: Database) -> list[dict]:
    return db.query(
        "SELECT o.*, e.full_name, e.title, e.linkedin_url, e.email, c.name AS company_name, c.tier "
        "FROM outreach o JOIN executives e ON e.id=o.executive_id JOIN companies c ON c.id=e.company_id "
        "WHERE o.status='pending' AND o.archived_at IS NULL ORDER BY c.score DESC, o.created_at")


def ready_to_send(db: Database) -> list[dict]:
    return db.query(
        "SELECT o.*, e.full_name, e.title, e.linkedin_url, e.email, c.name AS company_name "
        "FROM outreach o JOIN executives e ON e.id=o.executive_id JOIN companies c ON c.id=e.company_id "
        "WHERE o.status='approved' AND o.archived_at IS NULL ORDER BY o.approved_at")
