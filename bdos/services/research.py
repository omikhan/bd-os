"""Search-assisted research: authorised search -> chosen results -> research skills."""
from __future__ import annotations

from bdos.adapters.search import SearchResult, get_provider
from bdos.db.connection import Database
from bdos.skills import company_research


def search(db: Database, query: str, *, company_id: int | None = None, limit: int = 8,
           recent_days: int | None = None, provider: str | None = None) -> list[SearchResult]:
    p = get_provider(provider)
    results = p.search(query, limit, recent_days=recent_days)
    db.log("search", "companies", company_id, {"provider": p.name, "query": query, "results": len(results)})
    return results


def research_from_results(db: Database, company_id: int, results: list[SearchResult],
                          prefer_llm: bool = True) -> dict:
    sources = [r.as_source() for r in results if (r.content or r.snippet)]
    if not sources:
        return {"mode": "none", "created": [], "dropped_ungrounded": [], "duplicates": 0}
    return company_research.run(db, company_id, sources, prefer_llm=prefer_llm)
