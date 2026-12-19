"""Free-tier guard for search APIs.

Every search is recorded with its credit cost. Before a search, the app checks
this month's usage; if the search would go past the free allowance (minus a
safety margin), it is refused unless the user explicitly approves that search.
Local counts cover searches made by this app only; the provider's dashboard
remains the authority.
"""
from __future__ import annotations

from datetime import datetime, timezone

from bdos import config
from bdos.db.connection import Database


class QuotaExceeded(RuntimeError):
    def __init__(self, provider: str, used: int, cost: int, limit: int):
        super().__init__(
            f"{provider} free tier: {used} of {limit} credits used this month; this search needs {cost} more. "
            "Approve explicitly to go past the free allowance.")
        self.provider, self.used, self.cost, self.limit = provider, used, cost, limit


def period(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def limit_for(provider: str) -> int | None:
    free = config.SEARCH_MONTHLY_FREE_CREDITS.get(provider)
    return None if free is None else max(0, free - config.SEARCH_SAFETY_MARGIN)


def used(db: Database, provider: str, now: datetime | None = None) -> int:
    return int(db.scalar("SELECT COALESCE(SUM(units),0) FROM api_usage WHERE provider=? AND period=?",
                         (provider, period(now))) or 0)


def status(db: Database, provider: str, now: datetime | None = None) -> dict:
    lim = limit_for(provider)
    u = used(db, provider, now)
    return {"provider": provider, "used": u, "limit": lim,
            "free_total": config.SEARCH_MONTHLY_FREE_CREDITS.get(provider),
            "remaining": None if lim is None else max(0, lim - u),
            "pct": None if not lim else round(100 * u / lim, 1),
            "warn": bool(lim) and 100 * u / lim >= config.SEARCH_WARN_AT_PCT}


def check(db: Database, provider: str, cost: int, approve_over_quota: bool = False) -> None:
    lim = limit_for(provider)
    if lim is None:
        return
    u = used(db, provider)
    if u + cost > lim and not approve_over_quota:
        raise QuotaExceeded(provider, u, cost, lim)


def record(db: Database, provider: str, cost: int, detail: str = "", over_quota_approved: bool = False) -> None:
    db.insert("api_usage", {"provider": provider, "units": cost, "period": period(),
                            "detail": detail[:200], "over_quota_approved": int(over_quota_approved)},
              action="api_usage")
