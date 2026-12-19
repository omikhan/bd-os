"""Skill: weekly campaign review. Facts come only from the database."""
from __future__ import annotations

from datetime import date

from bdos.db.connection import Database
from bdos.services.reports import weekly_report


def run(db: Database, week_start: date | None = None) -> str:
    r = weekly_report(db, week_start)
    m = r["metrics"]
    lines = [f"# Weekly campaign review: {r['week_start']} to {r['week_end']}", "", "## Activity",
             f"- Companies added: {m['companies_added']}; executives added: {m['executives_added']}",
             f"- Evidence confirmed: {m['evidence_confirmed']}",
             f"- Drafts created: {m['drafts_created']}; approved: {m['approved']}; rejected: {m['rejected']}",
             f"- Sent: {m['sent']}; replies: {m['replies']} (reply rate {m['reply_rate_pct']}%)",
             f"- Meetings held: {m['meetings_held']}; opportunities created: {m['opportunities_created']}", ""]
    if r["sent_by_channel"]:
        lines.append("## Sent by channel")
        lines += [f"- {c['channel']}: {c['n']}" for c in r["sent_by_channel"]]
        lines.append("")
    lines.append("## Pipeline")
    lines += [f"- {p['type']} / {p['stage']}: {p['n']} (PKR {p['value_pkr']:,})" for p in r["pipeline"]] or ["- Empty"]
    lines += ["", "## Coverage by tier"] + [f"- {t['tier']}: {t['n']}" for t in r["companies_by_tier"]]
    lines += ["", "## Coverage by city"] + [f"- {c['city']}: {c['n']}" for c in r["companies_by_city"]]
    recs = []
    if m["sent"] and m["reply_rate_pct"] < 15:
        recs.append("Reply rate under 15%: tighten hooks to specific, recent evidence.")
    if m["rejected"] > m["approved"]:
        recs.append("More drafts rejected than approved: review templates and evidence quality.")
    if not m["sent"]:
        recs.append("Nothing sent this week: clear the approval queue and send approved drafts.")
    if any(t["tier"] in ("Unverified", "Unscored") and t["n"] > 0 for t in r["companies_by_tier"]):
        recs.append("Research unverified companies before drafting outreach.")
    lines += ["", "## Next week"] + ([f"- {x}" for x in recs] or ["- Keep the current cadence."])
    return "\n".join(lines)
