"""Skill: follow-up drafting. Short, polite, adds value; stops after the max touches."""
from __future__ import annotations

from bdos import config
from bdos.db.connection import Database
from bdos.services.prospects import company_evidence
from bdos.services.compliance import check_draft
from bdos.skills.base import advisor_blurb, load_prompt, use_llm
from bdos.skills.outreach_personalization import CATEGORY_PHRASES, first_name


def run(db: Database, executive_id: int, channel: str = "email", prefer_llm: bool = True) -> dict:
    ex = db.get("executives", executive_id)
    company = db.get("companies", ex["company_id"])
    history = db.query("SELECT * FROM outreach WHERE executive_id=? AND status IN ('sent','replied') "
                       "ORDER BY sent_at", (executive_id,))
    if any(h["status"] == "replied" for h in history):
        return {"skip": True, "reason": "Contact has replied; continue the conversation personally."}
    sent = len(history)
    if sent >= config.MAX_TOUCHES_WITHOUT_REPLY:
        return {"skip": True, "reason": f"{sent} touches without reply; contact paused."}
    if sent == 0:
        return {"skip": True, "reason": "No outreach sent yet; use outreach personalisation."}
    last = history[-1]
    since = last["sent_at"] or ""
    newer = [e for e in company_evidence(db, company["id"]) if (e["published_date"] or e["captured_at"]) > since
             and e["entity_type"] == "company"]
    fn = first_name(ex["full_name"])
    sender = config.ADVISOR_PROFILE["name"]
    if newer:
        e = newer[0]
        value = (f"I also noticed {company['name']}'s {CATEGORY_PHRASES.get(e['category'], 'news')}: "
                 f"\"{e['claim']}\" It would be good to hear how this fits your plans.")
        ev_ids = [e["id"]]
    else:
        value = ("Happy to share a short note on approaches peers have used to get more value from "
                 "existing data and AI investments, if useful.")
        ev_ids = [int(i) for i in (last["evidence_ids"] or "[]").strip("[]").split(",") if i.strip()]
    if channel == "email":
        subject = f"Re: {last['subject']}" if last["subject"] else f"Following up: {company['name']}"
        body = (f"Dear {fn},\n\nI wanted to follow up briefly on my earlier note. {value}\n\n"
                f"Would a short call in the next few weeks suit you?\n\nKind regards,\n{sender}")
    else:
        subject = None
        body = (f"Hi {fn}, thanks for connecting. {value} Would a short call in the coming weeks suit you?")
        if len(body) > 1900:
            body = body[:1900]
    mode = "template"
    if use_llm(prefer_llm):
        try:
            import json
            from bdos.adapters import llm
            _, system = load_prompt("follow_up")
            data = llm.complete_json(system, json.dumps({
                "advisor": advisor_blurb(), "channel": channel, "touch_number": sent + 1,
                "executive": {"first_name": fn, "title": ex["title"]}, "company": company["name"],
                "previous_messages": [{"subject": h["subject"], "body": h["body"], "sent_at": h["sent_at"]}
                                      for h in history],
                "new_evidence": [{"id": e["id"], "claim": e["claim"]} for e in newer[:5]],
            }))
            valid = {e["id"] for e in newer} | set(ev_ids)
            cand_body = data.get("body", "")
            cand_subject = data.get("subject") if channel == "email" else None
            cand_ids = [i for i in data.get("evidence_ids", []) if i in valid] or ev_ids
            comp = check_draft(cand_body, subject=cand_subject, channel=channel, touch_number=sent + 1,
                               objective=None, executive=ex, evidence_ids=cand_ids)
            if comp["ok"]:
                subject, body, ev_ids, mode = cand_subject or subject, cand_body, cand_ids, "llm"
        except Exception:
            pass
    return {"skip": False, "channel": channel, "subject": subject, "body": body,
            "touch_number": sent + 1, "evidence_ids": ev_ids, "mode": mode}
