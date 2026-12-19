"""Skill: company research.

Input: public text the user pasted or a permitted search result, each with its URL.
Output: suggested evidence items. Every claim is a sentence quoted from a supplied
source, so nothing is invented. Suggestions wait for confirmation.
"""
from __future__ import annotations

import json
import re

from bdos.db.connection import Database, DuplicateError
from bdos.services import prospects
from bdos.services.normalize import is_http_url
from bdos.skills.base import grounded_in, load_prompt, source_urls, use_llm

SIGNALS = {
    "investment": [
        "digital", "data", "analytics", "artificial intelligence", " ai ", "machine learning", "cloud",
        "core banking", "erp", "sap", "oracle", "automation", "transformation", "data warehouse",
        "data lake", "crm", "mobile app", "fintech", "cyber", "platform", "modernis", "moderniz",
    ],
    "trigger": [
        "appointed", "joins as", "new ceo", "new chief", "merger", "acquisition", "acquire",
        "amalgamation", "licence", "license", "regulation", "directive", "ipo", "listing", "expansion",
        "launch", "partnership", "strategic plan",
    ],
    "scale": [
        "employees", "branches", "revenue", "turnover", "market capitalisation", "market capitalization",
        "listed on", "psx", "largest", "plants", "factories", "customers", "billion", "million",
    ],
    "opportunity": [
        "hiring", "vacancy", "we are looking for", "request for proposal", "rfp", "tender",
        "expression of interest", "head of data", "chief data", "data governance",
    ],
}


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", " ".join(text.split()))
    return [p.strip() for p in parts if 40 <= len(p.strip()) <= 400]


def _categorise(sentence: str) -> str | None:
    s = f" {sentence.lower()} "
    for cat in ["opportunity", "trigger", "investment", "scale"]:
        if any(k in s for k in SIGNALS[cat]):
            return cat
    return None


def extract_template(sources: list[dict], max_per_source: int = 8) -> list[dict]:
    out = []
    for src in sources:
        n = 0
        for sent in _sentences(src.get("text") or ""):
            cat = _categorise(sent)
            if cat:
                out.append({"claim": sent, "category": cat, "source_url": src["url"],
                            "source_type": src.get("source_type"),
                            "published_date": src.get("published_date")})
                n += 1
                if n >= max_per_source:
                    break
    return out


def extract_llm(company: dict, sources: list[dict]) -> list[dict]:
    from bdos.adapters import llm
    version, system = load_prompt("company_research")
    payload = {"company": {k: company.get(k) for k in ("name", "industry", "city")},
               "sources": [{"url": s["url"], "text": s["text"][:20000]} for s in sources]}
    data = llm.complete_json(system, json.dumps(payload))
    return data.get("evidence", [])


def run(db: Database, company_id: int, sources: list[dict], prefer_llm: bool = True) -> dict:
    """sources: [{'url': ..., 'text': ..., 'source_type': ..., 'published_date': ...}]"""
    company = db.get("companies", company_id)
    if company is None:
        raise KeyError("Company not found")
    bad = [s for s in sources if not is_http_url(s.get("url")) or "linkedin.com" in s.get("url", "").lower()]
    if bad:
        raise ValueError("Each source needs a public http(s) URL; LinkedIn pages are not permitted sources")
    mode = "llm" if use_llm(prefer_llm) else "template"
    items = extract_llm(company, sources) if mode == "llm" else extract_template(sources)
    allowed = source_urls(sources)
    created, dropped, dupes = [], [], 0
    for it in items:
        # Grounding: URL must be one we supplied; claim must be quoted from that source.
        if it.get("source_url") not in allowed or not grounded_in(it.get("claim", ""), sources):
            dropped.append(it)
            continue
        try:
            eid = prospects.add_evidence(
                db, "company", company_id, it["claim"], it["source_url"],
                category=it.get("category") if it.get("category") in SIGNALS else "general",
                source_type=it.get("source_type"), published_date=it.get("published_date"),
                status="suggested", origin=f"skill:company_research:{mode}")
            created.append(eid)
        except DuplicateError:
            dupes += 1
    db.log("skill_run", "companies", company_id, {"skill": "company_research", "mode": mode,
                                                   "created": len(created), "dropped": len(dropped)})
    return {"mode": mode, "created": created, "dropped_ungrounded": dropped, "duplicates": dupes}
