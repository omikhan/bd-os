"""Shared skill plumbing: prompt loading, mode selection, grounding checks."""
from __future__ import annotations

from pathlib import Path

from bdos import config
from bdos.adapters import llm

PROMPT_DIR = Path(__file__).with_name("prompts")


def load_prompt(name: str) -> tuple[str, str]:
    """Return (version, text) for a prompt file. First line is '# version: vN'."""
    text = (PROMPT_DIR / f"{name}.md").read_text()
    first, _, rest = text.partition("\n")
    version = first.split(":", 1)[1].strip() if first.startswith("# version:") else "v0"
    return version, rest.strip()


def use_llm(prefer_llm: bool) -> bool:
    return prefer_llm and llm.available()


def advisor_blurb() -> str:
    p = config.ADVISOR_PROFILE
    return f"{p['headline']}; {p['experience']}."


def grounded_in(text: str, sources: list[dict]) -> bool:
    """True if `text` appears verbatim (case-insensitive) in one of the sources."""
    t = " ".join(text.lower().split())
    return any(t in " ".join((s.get("text") or "").lower().split()) for s in sources)


def source_urls(sources: list[dict]) -> set[str]:
    return {s["url"].strip() for s in sources if s.get("url")}
