"""Skill: executive discovery.

Finds named leaders in text the user supplies (annual report leadership pages,
press releases, company websites). Names are only returned when they appear
verbatim in a supplied source next to a senior title. LinkedIn URLs are never
guessed; the user pastes them after checking the profile manually.
"""
from __future__ import annotations

import json
import re

from bdos.services.normalize import is_http_url
from bdos.skills.base import grounded_in, load_prompt, use_llm

TITLE_MAP = [
    (r"chief executive officer|\bceo\b|president (and|&) ceo|managing director", "CEO"),
    (r"chief information officer|\bcio\b", "CIO"),
    (r"chief financial officer|\bcfo\b", "CFO"),
    (r"chief data( and analytics| & analytics| and ai)? officer|\bcdo\b|\bcdao\b", "CDO"),
    (r"chief technology officer|\bcto\b", "CTO"),
    (r"chief operating officer|\bcoo\b", "COO"),
    (r"chief digital officer|head of digital|digital transformation|chief transformation officer", "Transformation"),
]
_NAME = r"((?:Mr\.?|Ms\.?|Mrs\.?|Dr\.?|Syed|Mian)?\s?[A-Z][a-z]+(?:\s[A-Z][a-z]+){1,3})"
_TITLE = r"((?:[A-Z][A-Za-z&]+\s){0,6}(?:Officer|Director|President|Head of [A-Z][A-Za-z ]+|CEO|CFO|CIO|CDO|CTO|COO))"
PATTERNS = [
    re.compile(_NAME + r"\s*[,\-\u2013\u2014|]\s*" + _TITLE),
    re.compile(_TITLE + r"\s*[,\-\u2013\u2014:|]\s*" + _NAME),
]


def _function(title: str) -> str | None:
    t = title.lower()
    for pat, fn in TITLE_MAP:
        if re.search(pat, t):
            return fn
    return None


def discover_template(sources: list[dict]) -> list[dict]:
    found: dict[tuple, dict] = {}
    for src in sources:
        text = " ".join((src.get("text") or "").split())
        for i, pat in enumerate(PATTERNS):
            for m in pat.finditer(text):
                name, title = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
                name, title = name.strip(), title.strip()
                fn = _function(title)
                if not fn:
                    continue
                key = (name.lower(), src["url"])
                found.setdefault(key, {"full_name": name, "title": title, "function": fn,
                                       "source_url": src["url"], "quote": m.group(0)})
    return list(found.values())


def run(company: dict, sources: list[dict], prefer_llm: bool = True) -> dict:
    for s in sources:
        if not is_http_url(s.get("url")) or "linkedin.com" in s["url"].lower():
            raise ValueError("Each source needs a public http(s) URL; LinkedIn pages are not permitted sources")
    mode = "llm" if use_llm(prefer_llm) else "template"
    if mode == "llm":
        from bdos.adapters import llm
        _, system = load_prompt("executive_discovery")
        data = llm.complete_json(system, json.dumps({
            "company": company.get("name"),
            "sources": [{"url": s["url"], "text": s["text"][:20000]} for s in sources]}))
        candidates = data.get("executives", [])
    else:
        candidates = discover_template(sources)
    urls = {s["url"] for s in sources}
    kept = [c for c in candidates
            if c.get("source_url") in urls and grounded_in(c.get("full_name", ""), sources)
            and grounded_in(c.get("title", ""), sources)]
    return {"mode": mode, "candidates": kept, "dropped": len(candidates) - len(kept)}
