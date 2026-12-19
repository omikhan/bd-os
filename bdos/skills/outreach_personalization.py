"""Skill: outreach personalisation.

Produces a LinkedIn connection note (always under 300 characters) and a business
email, grounded in confirmed evidence. Tone: complement and accelerate existing
investments. Reqify is never introduced in first-touch consulting outreach.
"""
from __future__ import annotations

import json

from bdos import config
from bdos.db.connection import Database
from bdos.services.compliance import check_draft
from bdos.services.prospects import company_evidence
from bdos.skills.base import advisor_blurb, load_prompt, use_llm

INDUSTRY_ANGLES = {
    "banking": "data governance aligned with SBP expectations, customer analytics and AI in credit and risk",
    "fmcg": "demand forecasting, distributor and retail analytics, and trade-spend optimisation",
    "pharmaceuticals": "supply chain visibility, regulatory data quality and commercial analytics",
    "textiles": "export order analytics, production efficiency and energy-cost optimisation",
    "manufacturing": "plant data, predictive maintenance and integrated planning",
    "energy": "asset analytics, loss reduction and regulatory reporting",
    "utilities": "smart metering data, loss reduction and customer analytics",
    "logistics": "network visibility, route and capacity optimisation",
    "conglomerate": "group-wide data platforms, shared analytics capabilities and portfolio insight",
}
CATEGORY_PHRASES = {
    "investment": "recent data and digital investments",
    "trigger": "recent developments",
    "opportunity": "current data and AI priorities",
    "scale": "growth",
    "leadership": "leadership agenda",
    "general": "work",
}


def first_name(full_name: str) -> str:
    parts = [p for p in full_name.replace(".", "").split()
             if p.lower() not in {"mr", "mrs", "ms", "dr", "syed", "mian", "engr"}]
    return parts[0] if parts else full_name.split()[0]


def _pick_evidence(ev: list[dict]) -> dict | None:
    order = ["investment", "trigger", "opportunity", "scale", "general"]
    company_level = [e for e in ev if e["entity_type"] == "company"]
    for cat in order:
        for e in company_level:
            if e["category"] == cat:
                return e
    return None


def _fit(note: str, limit: int) -> str:
    return note if len(note) <= limit else note[: limit - 1].rsplit(" ", 1)[0].rstrip(",;") + "."


def linkedin_note(ex: dict, company: dict, ev: dict | None, objective: str) -> str:
    fn = first_name(ex["full_name"])
    phrase = CATEGORY_PHRASES.get(ev["category"], "work") if ev else "work"
    if objective == "job":
        variants = [
            f"Hi {fn}, I've been following {company['name']}'s {phrase}. I'm a data and AI leader "
            f"with 20+ years, including CDO roles in banking and the public sector, and would value "
            f"connecting and learning about your priorities.",
            f"Hi {fn}, following {company['name']}'s {phrase}. Data and AI leader, 20+ years incl. "
            f"CDO roles in banking and public sector. Would value connecting.",
        ]
    else:
        variants = [
            f"Hi {fn}, I've been following {company['name']}'s {phrase}. I advise leadership teams on "
            f"enterprise data and AI (20+ years, incl. CDO roles in banking and the public sector) and "
            f"would value connecting to exchange perspectives.",
            f"Hi {fn}, following {company['name']}'s {phrase}. I advise on enterprise data and AI "
            f"(20+ yrs, incl. CDO roles in banking). Would value connecting.",
        ]
    for v in variants:
        if len(v) <= config.LINKEDIN_NOTE_LIMIT:
            return v
    return _fit(variants[-1], config.LINKEDIN_NOTE_LIMIT)


def email(ex: dict, company: dict, ev: dict | None, objective: str) -> tuple[str, str]:
    fn = first_name(ex["full_name"])
    angle = INDUSTRY_ANGLES.get((company.get("industry") or "").lower(),
                                "data platforms, analytics and responsible AI adoption")
    sender = config.ADVISOR_PROFILE["name"]
    hook = (f"I read with interest about {company['name']}'s {CATEGORY_PHRASES.get(ev['category'], 'work')}, "
            f"in particular: \"{ev['claim']}\"") if ev else \
        f"I have been following {company['name']}'s progress with interest."
    if objective == "job":
        subject = f"Data and AI leadership at {company['name']}"
        body = (
            f"Dear {fn},\n\n{hook}\n\n"
            f"I am an enterprise data and AI leader with over 20 years of experience, including Chief Data "
            f"Officer and data leadership roles in banking and the public sector. As I plan my next senior "
            f"role in 2027, I am keen to understand how {company['name']} sees the next stage of its data and "
            f"AI agenda, and where an experienced leader could help build on the work already under way.\n\n"
            f"Would you be open to a short conversation in the coming weeks?\n\nKind regards,\n{sender}"
        )
    else:
        subject = f"{company['name']}'s data and AI agenda: an outside perspective"
        body = (
            f"Dear {fn},\n\n{hook}\n\n"
            f"I am an enterprise data and AI transformation advisor with over 20 years of experience, "
            f"including Chief Data Officer and data leadership roles in banking and the public sector. I work "
            f"with leadership teams to complement and accelerate the investments they have already made, "
            f"typically around {angle}.\n\n"
            f"Would you be open to a 20-minute conversation in the coming weeks? I would be glad to share what "
            f"has worked for peers and to learn about your priorities.\n\nKind regards,\n{sender}"
        )
    return subject, body


def run(db: Database, executive_id: int, channel: str, objective: str = "consulting",
        touch_number: int = 1, prefer_llm: bool = True) -> dict:
    ex = db.get("executives", executive_id)
    company = db.get("companies", ex["company_id"])
    ev_all = company_evidence(db, company["id"], status="confirmed")
    ev = _pick_evidence(ev_all)
    ev_ids = [ev["id"]] if ev else []
    mode = "llm" if use_llm(prefer_llm) else "template"
    if mode == "llm":
        from bdos.adapters import llm
        _, system = load_prompt("outreach_personalization")
        data = llm.complete_json(system, json.dumps({
            "advisor": advisor_blurb(), "objective": objective, "channel": channel,
            "touch_number": touch_number,
            "executive": {k: ex[k] for k in ("full_name", "title", "function")},
            "company": {k: company[k] for k in ("name", "industry", "city")},
            "evidence": [{"id": e["id"], "claim": e["claim"], "category": e["category"],
                          "source_url": e["source_url"]} for e in ev_all[:12]],
        }))
        subject, body = data.get("subject"), data.get("body", "")
        valid = {e["id"] for e in ev_all}
        ev_ids = [i for i in data.get("evidence_ids", []) if i in valid]
    elif channel == "email":
        subject, body = email(ex, company, ev, objective)
    else:
        subject, body = None, linkedin_note(ex, company, ev, objective)
    comp = check_draft(body, subject=subject, channel=channel, touch_number=touch_number,
                       objective=objective, executive=ex, evidence_ids=ev_ids)
    return {"mode": mode, "channel": channel, "subject": subject, "body": body,
            "evidence_ids": ev_ids, "compliance": comp, "char_count": len(body)}
