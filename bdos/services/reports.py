"""Daily action dashboard and weekly campaign report."""
from __future__ import annotations

from datetime import date, timedelta

from bdos.db.connection import Database
from bdos.services import followups as fu
from bdos.services import outreach as out
from bdos.services import relationships as rel


def daily_actions(db: Database, today: date | None = None) -> dict:
    today = today or date.today()
    untouched_a = db.query(
        "SELECT c.id, c.name, c.city, c.industry, c.score FROM companies c "
        "WHERE c.archived_at IS NULL AND c.tier='A' AND NOT EXISTS ("
        " SELECT 1 FROM outreach o JOIN executives e ON e.id=o.executive_id "
        " WHERE e.company_id=c.id AND o.status<>'rejected') ORDER BY c.score DESC")
    unverified = db.query(
        "SELECT id, name, city FROM companies WHERE archived_at IS NULL "
        "AND (tier IS NULL OR tier='Unverified') ORDER BY created_at DESC LIMIT 20")
    stale_opps = db.query(
        "SELECT o.id, o.title, o.stage, o.next_step, o.next_step_date, c.name AS company_name "
        "FROM opportunities o JOIN companies c ON c.id=o.company_id WHERE o.archived_at IS NULL "
        "AND o.stage NOT IN ('won','lost','parked') AND (o.next_step_date IS NULL OR o.next_step_date<=?)",
        (today.isoformat(),))
    return {
        "date": today.isoformat(),
        "pending_approvals": out.approval_queue(db),
        "ready_to_send": out.ready_to_send(db),
        "followups_due": fu.due(db, today),
        "meetings": [m for m in rel.upcoming_meetings(db, today)
                     if m["scheduled_at"][:10] <= (today + timedelta(days=7)).isoformat()],
        "tier_a_untouched": untouched_a,
        "needs_research": unverified,
        "opportunities_needing_action": stale_opps,
    }


def weekly_report(db: Database, week_start: date | None = None) -> dict:
    if week_start is None:
        t = date.today()
        week_start = t - timedelta(days=t.weekday())
    week_end = week_start + timedelta(days=7)
    s, e = week_start.isoformat(), week_end.isoformat()

    def count(sql: str) -> int:
        return int(db.scalar(sql, (s, e)) or 0)

    sent_by_channel = db.query(
        "SELECT channel, COUNT(*) AS n FROM outreach WHERE sent_at>=? AND sent_at<? GROUP BY channel", (s, e))
    sent = sum(r["n"] for r in sent_by_channel)
    replies = count("SELECT COUNT(*) FROM interactions WHERE direction='inbound' AND occurred_at>=? AND occurred_at<?")
    metrics = {
        "companies_added": count("SELECT COUNT(*) FROM companies WHERE created_at>=? AND created_at<?"),
        "executives_added": count("SELECT COUNT(*) FROM executives WHERE created_at>=? AND created_at<?"),
        "evidence_confirmed": count("SELECT COUNT(*) FROM evidence WHERE status='confirmed' AND updated_at>=? AND updated_at<?"),
        "drafts_created": count("SELECT COUNT(*) FROM outreach WHERE created_at>=? AND created_at<?"),
        "approved": count("SELECT COUNT(*) FROM approvals WHERE decision<>'rejected' AND decided_at>=? AND decided_at<?"),
        "rejected": count("SELECT COUNT(*) FROM approvals WHERE decision='rejected' AND decided_at>=? AND decided_at<?"),
        "sent": sent,
        "replies": replies,
        "reply_rate_pct": round(100 * replies / sent, 1) if sent else 0.0,
        "meetings_held": count("SELECT COUNT(*) FROM meetings WHERE status='held' AND substr(scheduled_at,1,10)>=? AND substr(scheduled_at,1,10)<?"),
        "opportunities_created": count("SELECT COUNT(*) FROM opportunities WHERE created_at>=? AND created_at<?"),
    }
    pipeline = db.query(
        "SELECT type, stage, COUNT(*) AS n, COALESCE(SUM(value_pkr),0) AS value_pkr FROM opportunities "
        "WHERE archived_at IS NULL GROUP BY type, stage ORDER BY type, stage")
    by_tier = db.query(
        "SELECT COALESCE(tier,'Unscored') AS tier, COUNT(*) AS n FROM companies WHERE archived_at IS NULL "
        "GROUP BY tier ORDER BY tier")
    by_city = db.query(
        "SELECT COALESCE(city,'Unknown') AS city, COUNT(*) AS n FROM companies WHERE archived_at IS NULL "
        "GROUP BY city ORDER BY n DESC")
    return {"week_start": s, "week_end": (week_end - timedelta(days=1)).isoformat(), "metrics": metrics,
            "sent_by_channel": sent_by_channel, "pipeline": pipeline, "companies_by_tier": by_tier,
            "companies_by_city": by_city}
