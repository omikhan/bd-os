"""Skill: prospect qualification. Wraps the scoring model and explains it."""
from __future__ import annotations

from bdos.db.connection import Database
from bdos.services.scoring import score_company

GAP_ACTIONS = {
    "geography": "Confirm HQ or main operating city from the company website or annual report.",
    "industry": "Confirm the industry from an official source.",
    "scale": "Add a scale fact (PSX listing, branches, headcount, revenue) with its source.",
    "investment": "Find published data, AI, digital, ERP or core-system initiatives (annual report, press).",
    "trigger": "Look for leadership changes, M&A, regulatory changes or expansion in the last 12 months.",
    "exec_access": "Add at least one verified C-level or transformation leader with a source URL.",
    "opportunity": "Check careers pages, tenders and EOIs for data or AI roles and projects.",
}


def run(db: Database, company_id: int) -> dict:
    result = score_company(db, company_id)
    lines = []
    for k, v in result["breakdown"].items():
        ev = ", ".join(f"#{i}" for i in v["evidence_ids"]) or "none"
        lines.append(f"- {k}: {v['points']}/{v['max']} ({v['why']}; evidence {ev})")
    result["rationale"] = "\n".join(lines)
    result["next_research"] = [GAP_ACTIONS[g] for g in result["gaps"]]
    return result
