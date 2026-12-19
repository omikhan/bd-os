"""Authorised search adapters.

Default provider: Tavily (free tier: 1,000 credits/month, no credit card).
Alternative: Brave Search API ($5 free monthly credit, card required).
Choose with BDOS_SEARCH_PROVIDER=tavily|brave|none and store the key as
TAVILY_API_KEY or BRAVE_API_KEY (OS keyring, environment or .env).

To add another provider, subclass SearchProvider and register it in PROVIDERS.
LinkedIn is always excluded: it is never queried, scraped or fetched.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from bdos.adapters.secrets import get_secret

BLOCKED_HOSTS = ("linkedin.com",)
TIMEOUT = 30


class SearchUnavailable(RuntimeError):
    pass


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    content: str = ""            # fuller page text when the provider returns it
    published_date: str | None = None
    extra: dict = field(default_factory=dict)

    def as_source(self) -> dict:
        """Shape used by the research skills: {'url', 'text', 'published_date'}."""
        return {"url": self.url, "text": self.content or self.snippet,
                "published_date": (self.published_date or "")[:10] or None, "source_type": "news"}


def _blocked(url: str) -> bool:
    host = urllib.parse.urlparse(url).hostname or ""
    return any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS)


def filter_permitted(results: list[SearchResult]) -> list[SearchResult]:
    return [r for r in results if not _blocked(r.url)]


def _http_json(req: urllib.request.Request) -> dict:
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 (fixed https hosts)
        return json.loads(resp.read().decode("utf-8"))


class SearchProvider:
    name = "none"
    key_name: str | None = None

    def credit_cost(self, **kwargs) -> int:
        """Credits one search consumes against the provider's monthly allowance."""
        return 1

    def configured(self) -> bool:
        return bool(self.key_name and get_secret(self.key_name))

    def search(self, query: str, limit: int = 8, *, recent_days: int | None = None,
               full_text: bool = True) -> list[SearchResult]:
        raise SearchUnavailable("No search provider configured. Set BDOS_SEARCH_PROVIDER and its API key.")


class TavilyProvider(SearchProvider):
    """https://docs.tavily.com/documentation/api-reference/endpoint/search"""
    name = "tavily"
    key_name = "TAVILY_API_KEY"
    URL = "https://api.tavily.com/search"

    def search(self, query, limit=8, *, recent_days=None, full_text=True):
        key = get_secret(self.key_name)
        if not key:
            raise SearchUnavailable("TAVILY_API_KEY is not set (free key at tavily.com, no card needed)")
        body = {"query": query, "max_results": max(1, min(limit, 20)), "search_depth": "basic",
                "exclude_domains": list(BLOCKED_HOSTS),
                "include_raw_content": "text" if full_text else False}
        if recent_days:
            body["time_range"] = "week" if recent_days <= 7 else "month" if recent_days <= 31 else "year"
        req = urllib.request.Request(self.URL, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {key}",
                                              "Content-Type": "application/json"})
        data = _http_json(req)
        out = [SearchResult(title=r.get("title", ""), url=r.get("url", ""), snippet=r.get("content", ""),
                            content=(r.get("raw_content") or "")[:30000],
                            published_date=r.get("published_date"), extra={"score": r.get("score")})
               for r in data.get("results", [])]
        return filter_permitted(out)


class BraveProvider(SearchProvider):
    """https://brave.com/search/api (snippets only; page text is not returned)."""
    name = "brave"
    key_name = "BRAVE_API_KEY"
    URL = "https://api.search.brave.com/res/v1/web/search"

    def search(self, query, limit=8, *, recent_days=None, full_text=True):
        key = get_secret(self.key_name)
        if not key:
            raise SearchUnavailable("BRAVE_API_KEY is not set")
        params = {"q": f"{query} -site:linkedin.com", "count": max(1, min(limit, 20))}
        if recent_days:
            params["freshness"] = "pw" if recent_days <= 7 else "pm" if recent_days <= 31 else "py"
        req = urllib.request.Request(f"{self.URL}?{urllib.parse.urlencode(params)}",
                                     headers={"X-Subscription-Token": key, "Accept": "application/json"})
        data = _http_json(req)
        out = [SearchResult(title=r.get("title", ""), url=r.get("url", ""),
                            snippet=r.get("description", ""), published_date=r.get("page_age"))
               for r in data.get("web", {}).get("results", [])]
        return filter_permitted(out)


PROVIDERS: dict[str, type[SearchProvider]] = {
    "tavily": TavilyProvider, "brave": BraveProvider, "none": SearchProvider,
}


def get_provider(name: str | None = None) -> SearchProvider:
    name = (name or os.environ.get("BDOS_SEARCH_PROVIDER") or "tavily").lower()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown search provider '{name}'. Options: {', '.join(PROVIDERS)}")
    return PROVIDERS[name]()


def company_queries(company: dict) -> list[str]:
    """Suggested research queries for a company. Kept neutral: no maturity assumptions."""
    n = company["name"]
    return [
        f"{n} digital transformation data analytics AI",
        f"{n} annual report strategy technology",
        f"{n} appoints chief executive OR chief information officer OR chief data officer",
        f"{n} expansion acquisition partnership announcement",
        f"{n} careers head of data analytics",
    ]
