"""Checks every outreach draft against the positioning and control rules."""
from __future__ import annotations

import re

from bdos import config

DEFICIT_PATTERNS = [
    r"poor data", r"low (data )?maturity", r"immature", r"lagging", r"behind the curve",
    r"falling behind", r"struggl", r"outdated", r"legacy mess", r"fix your data",
    r"data (is|are) a mess", r"lack of (a )?data", r"you (are|re) behind", r"weak data",
]
PLACEHOLDER_RE = re.compile(r"\{[^}]*\}|\[[A-Z][A-Za-z ]+\]|<[A-Z_ ]+>|\bTODO\b|\bXXX\b")
LINKEDIN_HOST_RE = re.compile(r"linkedin\.com/(voyager|api)|api\.linkedin", re.I)


def check_draft(body: str, *, subject: str | None = None, channel: str, touch_number: int,
                objective: str | None, executive: dict | None = None,
                evidence_ids: list[int] | None = None) -> dict:
    """Return {'ok': bool, 'errors': [...], 'warnings': [...]}.

    Errors block approval. Warnings are shown to the reviewer.
    """
    errors: list[str] = []
    warnings: list[str] = []
    text = f"{subject or ''}\n{body or ''}"
    low = text.lower()

    if not body or not body.strip():
        errors.append("Draft body is empty.")
    if channel == "linkedin_note" and len(body or "") > config.LINKEDIN_NOTE_LIMIT:
        errors.append(f"LinkedIn note is {len(body)} characters; limit is {config.LINKEDIN_NOTE_LIMIT}.")
    if channel == "email" and not (subject or "").strip():
        errors.append("Email needs a subject line.")
    if "reqify" in low and touch_number <= 1 and (objective or "consulting") != "reqify":
        errors.append("Reqify must not be mentioned in initial outreach.")
    for pat in DEFICIT_PATTERNS:
        if re.search(pat, low):
            errors.append(f"Deficit framing found ('{pat}'). Position as complementing existing investments.")
    if PLACEHOLDER_RE.search(text):
        errors.append("Unfilled placeholder found in draft.")
    if executive:
        if executive.get("do_not_contact"):
            errors.append("Executive is marked do-not-contact.")
        if not executive.get("source_url"):
            errors.append("Executive has no source URL; identity is unverified.")
        if channel == "email" and not executive.get("email"):
            warnings.append("No email address on file for this executive.")
        if channel.startswith("linkedin") and not executive.get("linkedin_url"):
            warnings.append("No LinkedIn profile URL on file; add it manually before sending.")
    if not evidence_ids:
        warnings.append("Draft is not grounded in any confirmed evidence item.")
    if channel == "email" and len((body or "").split()) > 180:
        warnings.append("Email is over 180 words; executives skim.")
    return {"ok": not errors, "errors": errors, "warnings": warnings}
