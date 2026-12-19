import io
import json

import pytest

from bdos.adapters import llm, search
from bdos.services import research
from bdos.skills import company_research, executive_discovery, outreach_personalization
from tests.conftest import SRC


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_tavily_request_and_linkedin_filter(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"] = req.full_url
        seen["auth"] = req.headers["Authorization"]
        seen["body"] = json.loads(req.data)
        return FakeResp(json.dumps({"results": [
            {"title": "News", "url": "https://news.example.com/a", "content": "snippet",
             "raw_content": "Demo Bank launched a cloud data platform for analytics.", "published_date": "2026-11-01"},
            {"title": "Profile", "url": "https://pk.linkedin.com/in/someone", "content": "x"},
        ]}).encode())

    monkeypatch.setattr(search.urllib.request, "urlopen", fake_urlopen)
    res = search.get_provider("tavily").search("Demo Bank data", 5, recent_days=30)
    assert seen["url"] == "https://api.tavily.com/search" and seen["auth"] == "Bearer tvly-test"
    assert "linkedin.com" in seen["body"]["exclude_domains"] and seen["body"]["time_range"] == "month"
    assert [r.url for r in res] == ["https://news.example.com/a"]
    assert res[0].as_source()["published_date"] == "2026-11-01"


def test_brave_request(monkeypatch):
    monkeypatch.setenv("BRAVE_API_KEY", "b-test")
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"] = req.full_url
        seen["token"] = req.headers["X-subscription-token"]
        return FakeResp(json.dumps({"web": {"results": [
            {"title": "T", "url": "https://example.com/x", "description": "d"}]}}).encode())

    monkeypatch.setattr(search.urllib.request, "urlopen", fake_urlopen)
    res = search.get_provider("brave").search("Demo", 3)
    assert "api.search.brave.com" in seen["url"] and "-site%3Alinkedin.com" in seen["url"]
    assert seen["token"] == "b-test" and res[0].snippet == "d"


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setattr(search, "get_secret", lambda n: None)
    with pytest.raises(search.SearchUnavailable):
        search.TavilyProvider().search("x")


def test_unknown_provider():
    with pytest.raises(ValueError):
        search.get_provider("bing-scraper")


def test_research_from_results_creates_suggestions(db, company):
    r = search.SearchResult("t", SRC, "s", content="In 2025 the bank launched a cloud-based data platform "
                                                   "to support analytics and AI use cases.")
    out = research.research_from_results(db, company, [r], prefer_llm=False)
    assert len(out["created"]) == 1


def _fake_llm(monkeypatch, payload):
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "complete_json", lambda system, user, **k: payload)
    monkeypatch.delenv("BDOS_LLM_DISABLED", raising=False)


def test_llm_research_drops_fabricated_claims(db, company, monkeypatch):
    text = "Demo Bank launched a new mobile banking platform in March 2026 for retail customers."
    _fake_llm(monkeypatch, {"evidence": [
        {"claim": text, "category": "investment", "source_url": SRC},
        {"claim": "Demo Bank plans to spend $50m on AI.", "category": "investment", "source_url": SRC},
        {"claim": text, "category": "investment", "source_url": "https://made-up.example.org"},
    ]})
    r = company_research.run(db, company, [{"url": SRC, "text": text}])
    assert r["mode"] == "llm" and len(r["created"]) == 1 and len(r["dropped_ungrounded"]) == 2


def test_llm_discovery_drops_invented_people(db, company, monkeypatch):
    text = "Leadership team: Test Person, Chief Information Officer."
    _fake_llm(monkeypatch, {"executives": [
        {"full_name": "Test Person", "title": "Chief Information Officer", "function": "CIO", "source_url": SRC},
        {"full_name": "Invented Human", "title": "Chief Data Officer", "function": "CDO", "source_url": SRC},
    ]})
    r = executive_discovery.run(db.get("companies", company), [{"url": SRC, "text": text}])
    assert [c["full_name"] for c in r["candidates"]] == ["Test Person"]


def test_llm_outreach_keeps_only_real_evidence_ids_and_runs_compliance(db, evidenced, exec_id, monkeypatch):
    _fake_llm(monkeypatch, {"subject": None, "body": "Hi Test, Reqify could fix your poor data.",
                            "evidence_ids": [999]})
    r = outreach_personalization.run(db, exec_id, "linkedin_note")
    assert r["mode"] == "llm" and r["evidence_ids"] == [] and not r["compliance"]["ok"]


def _fake_search(monkeypatch):
    calls = []

    def fake(self, query, limit=8, **k):
        calls.append(query)
        return [search.SearchResult("t", "https://example.com/r", "s")]
    monkeypatch.setattr(search.TavilyProvider, "search", fake)
    return calls


def test_quota_blocks_before_calling_api(db, monkeypatch):
    from bdos import config
    from bdos.services import quota
    monkeypatch.setitem(config.SEARCH_MONTHLY_FREE_CREDITS, "tavily", 23)
    monkeypatch.setattr(config, "SEARCH_SAFETY_MARGIN", 20)   # effective limit 3
    calls = _fake_search(monkeypatch)
    for _ in range(3):
        research.search(db, "q", provider="tavily")
    with pytest.raises(quota.QuotaExceeded):
        research.search(db, "q4", provider="tavily")
    assert len(calls) == 3                                    # no API call when over quota
    research.search(db, "q4", provider="tavily", approve_over_quota=True)
    assert len(calls) == 4
    s = quota.status(db, "tavily")
    assert s["used"] == 4 and s["remaining"] == 0 and s["warn"]
    assert db.scalar("SELECT over_quota_approved FROM api_usage ORDER BY id DESC LIMIT 1") == 1


def test_quota_is_per_month(db, monkeypatch):
    from datetime import datetime, timezone
    from bdos.services import quota
    db.insert("api_usage", {"provider": "tavily", "units": 999, "period": "2020-01"})
    assert quota.used(db, "tavily") == 0
    assert quota.used(db, "tavily", datetime(2020, 1, 15, tzinfo=timezone.utc)) == 999


def test_default_free_limit_is_tavily_free_tier():
    from bdos.services import quota
    assert quota.limit_for("tavily") == 980
