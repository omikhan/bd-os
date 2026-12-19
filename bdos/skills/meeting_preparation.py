"""Skill: meeting preparation brief with discovery questions."""
from __future__ import annotations

import json

from bdos.db.connection import Database
from bdos.skills.base import advisor_blurb, load_prompt, use_llm
from bdos.services.prospects import company_evidence
from bdos.services.relationships import timeline

CORE_QUESTIONS = [
    "Which business outcomes are your data and AI investments expected to deliver over the next 12 to 24 months?",
    "Which initiatives already under way are you most keen to accelerate?",
    "How are data ownership and governance organised today, and what is working well?",
    "Where do business teams feel they get the most value from data today?",
    "What does your current platform landscape look like, and what changes are planned?",
    "How are AI use cases identified, prioritised and moved into production?",
    "How do you measure value from data and analytics at board level?",
    "What capabilities would you like to build in-house versus with partners?",
]
INDUSTRY_QUESTIONS = {
    "banking": ["How are SBP reporting and data quality expectations shaping your roadmap?",
                "Where could AI add most value across credit, fraud, collections or customer service?"],
    "fmcg": ["How much visibility do you have into secondary and tertiary sales?",
             "Where would better forecasting change decisions most?"],
    "pharmaceuticals": ["How connected are commercial, supply and quality data today?",
                        "What regulatory data requirements are growing fastest?"],
    "textiles": ["How do buyers' traceability and ESG demands affect your data needs?",
                 "Where would better production data cut cost or energy use?"],
    "manufacturing": ["How is plant and machine data used in planning today?",
                      "What would predictive maintenance be worth on your critical lines?"],
    "energy": ["How are asset and operational data brought together today?",
               "Which regulatory reports take the most manual effort?"],
    "utilities": ["How are metering and billing data used to reduce losses?",
                  "Where could customer analytics improve recovery or service?"],
    "logistics": ["How real-time is your view of shipments and capacity?",
                  "Where would optimisation give the fastest payback?"],
    "conglomerate": ["Which data capabilities could be shared across group companies?",
                     "How does the group compare performance across businesses today?"],
}
ROLE_QUESTIONS = {
    "CEO": ["Where do you want data and AI to show up in the group's strategy over the next three years?"],
    "CFO": ["How confident is the board in the numbers behind key decisions, and how fast do they arrive?"],
    "CIO": ["How is your team balancing platform modernisation with delivering new use cases?"],
    "CDO": ["What is your mandate, and where would extra senior capacity help most?"],
    "CTO": ["Which architecture decisions in the next year matter most for data and AI?"],
    "COO": ["Which operational decisions would benefit most from better data?"],
    "Transformation": ["Which transformation milestones are most at risk, and why?"],
}


def run(db: Database, executive_id: int, meeting_id: int | None = None, prefer_llm: bool = True) -> str:
    ex = db.get("executives", executive_id)
    co = db.get("companies", ex["company_id"])
    ev = company_evidence(db, co["id"])
    hist = timeline(db, executive_id=executive_id)[:10]
    opps = db.query("SELECT * FROM opportunities WHERE company_id=? AND archived_at IS NULL", (co["id"],))
    ind = (co["industry"] or "").lower()
    qs = CORE_QUESTIONS + INDUSTRY_QUESTIONS.get(ind, []) + ROLE_QUESTIONS.get(ex["function"] or "", [])
    lines = [f"# Meeting brief: {ex['full_name']}, {ex['title']} at {co['name']}", "",
             "## Context",
             f"- Company: {co['name']} ({co['industry'] or 'industry n/a'}, {co['city'] or 'city n/a'})",
             f"- Score: {co['score'] if co['score'] is not None else 'not scored'} (tier {co['tier'] or 'n/a'})",
             f"- Relationship: {ex['relationship']}",
             f"- Identity source: {ex['source_url']}", ""]
    lines.append("## What they have said publicly (confirmed evidence)")
    if ev:
        for e in ev[:10]:
            lines.append(f"- [{e['category']}] {e['claim']} ([source]({e['source_url']}))")
    else:
        lines.append("- No confirmed evidence yet. Research before the meeting.")
    lines += ["", "## History"]
    lines += [f"- {h['occurred_at']}: {h['direction']} {h['channel']}: {h['summary']}" for h in hist] or ["- No interactions logged."]
    if opps:
        lines += ["", "## Open opportunities"]
        lines += [f"- {o['title']} ({o['type']}, {o['stage']})" for o in opps]
    lines += ["", "## Positioning",
              "- Lead with their stated priorities; offer to complement and accelerate existing work.",
              "- Do not introduce Reqify unless they raise a related need and the relationship is established.",
              "", "## Discovery questions"]
    lines += [f"{i}. {q}" for i, q in enumerate(qs, 1)]
    if use_llm(prefer_llm) and ev:
        try:
            from bdos.adapters import llm
            _, system = load_prompt("meeting_preparation")
            data = llm.complete_json(system, json.dumps({
                "advisor": advisor_blurb(),
                "executive": {"title": ex["title"], "function": ex["function"]},
                "company": {"name": co["name"], "industry": co["industry"], "city": co["city"]},
                "evidence": [{"id": e["id"], "claim": e["claim"], "category": e["category"]} for e in ev[:15]],
                "history": [h["summary"] for h in hist],
            }))
            valid = {e["id"] for e in ev}
            hyps = [h for h in data.get("hypotheses", []) if set(h.get("evidence_ids", [])) <= valid
                    and h.get("evidence_ids")]
            if hyps:
                lines += ["", "## Hypotheses to test (Claude, grounded in evidence)"]
                lines += [f"- {h['text']} (evidence {', '.join('#' + str(i) for i in h['evidence_ids'])})" for h in hyps]
            tq = data.get("tailored_questions", [])
            if tq:
                lines += ["", "## Tailored questions (Claude)"]
                lines += [f"- {q}" for q in tq[:8]]
        except Exception as exc:  # LLM problems must not block the brief
            lines += ["", f"_Claude section skipped: {exc}_"]
    lines += ["", "## After the meeting", "- Log notes and outcome, agree a next step and date, update the opportunity."]
    brief = "\n".join(lines)
    if meeting_id:
        db.update("meetings", meeting_id, {"brief_md": brief}, action="meeting_brief")
    db.log("skill_run", "executives", executive_id, {"skill": "meeting_preparation"})
    return brief
