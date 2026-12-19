"""Normalisation helpers used for deduplication keys and validation."""
from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from urllib.parse import urlparse

_COMPANY_SUFFIXES = {
    "limited", "ltd", "pvt", "private", "plc", "inc", "co", "company", "corporation",
    "corp", "the", "llc", "pakistan", "pk", "group", "holdings",
}
_HONORIFICS = {"mr", "mrs", "ms", "dr", "engr", "eng", "prof", "syed_"}


def _clean(text: str) -> str:
    text = (text or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def company_key(name: str) -> str:
    words = [w for w in _clean(name).split() if w not in _COMPANY_SUFFIXES]
    key = " ".join(words)
    return key or _clean(name)


def name_key(full_name: str) -> str:
    words = [w for w in _clean(full_name).split() if w not in _HONORIFICS]
    return " ".join(words)


def title_key(title: str) -> str:
    return _clean(title)


def normalize_domain(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    if "://" not in value:
        value = "http://" + value
    host = urlparse(value).hostname or ""
    host = host.removeprefix("www.")
    return host or None


def is_http_url(value: str | None) -> bool:
    if not value:
        return False
    p = urlparse(value.strip())
    return p.scheme in {"http", "https"} and bool(p.netloc) and "." in p.netloc


_LINKEDIN_RE = re.compile(r"^https?://([a-z]{2,3}\.)?(www\.)?linkedin\.com/in/([A-Za-z0-9\-_%]+)/?", re.I)


def normalize_linkedin(url: str | None) -> str | None:
    """Validate and normalise a LinkedIn *profile* URL that the user pasted.

    This never contacts LinkedIn. It only checks the shape of the link.
    """
    if not url:
        return None
    m = _LINKEDIN_RE.match(url.strip())
    if not m:
        raise ValueError("LinkedIn URL must look like https://www.linkedin.com/in/<profile>")
    return f"https://www.linkedin.com/in/{m.group(3).lower()}"


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    email = email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise ValueError(f"Invalid email address: {email}")
    return email


def text_hash(*parts: str | None) -> str:
    joined = "\u241f".join((p or "").strip() for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()
