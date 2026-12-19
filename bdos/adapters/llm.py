"""LLM adapter: Claude via the official Anthropic SDK.

Claude is the default engine for the AI skills. If the SDK is not installed or
no credentials are found, `available()` returns False and skills fall back to
deterministic template mode, so the app always works offline.

Credentials, in order: ANTHROPIC_API_KEY from the OS keyring / environment /
.env (see adapters/secrets.py), or a profile created with `ant auth login`.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from bdos.adapters.secrets import get_secret

DEFAULT_MODEL = os.environ.get("BDOS_LLM_MODEL", "claude-opus-5-5")
DEFAULT_EFFORT = os.environ.get("BDOS_LLM_EFFORT", "medium")


class LLMUnavailable(RuntimeError):
    pass


def _ant_profile_exists() -> bool:
    return (Path.home() / ".config" / "anthropic").exists()


def available() -> bool:
    if os.environ.get("BDOS_LLM_DISABLED") == "1":
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(get_secret("ANTHROPIC_API_KEY")) or _ant_profile_exists()


def status() -> str:
    if os.environ.get("BDOS_LLM_DISABLED") == "1":
        return "disabled"
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return "anthropic package not installed"
    if get_secret("ANTHROPIC_API_KEY"):
        return f"ready ({DEFAULT_MODEL}, API key)"
    if _ant_profile_exists():
        return f"ready ({DEFAULT_MODEL}, ant profile)"
    return "no credentials"


def _client():
    import anthropic
    key = get_secret("ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def complete_json(system: str, user: str, *, max_tokens: int = 16000, effort: str | None = None) -> dict:
    """Ask Claude for a single JSON object and parse it."""
    if not available():
        raise LLMUnavailable("Claude is not configured (install 'anthropic' and set ANTHROPIC_API_KEY)")
    resp = _client().beta.messages.create(
        model=DEFAULT_MODEL,
        max_tokens=max_tokens,
        system=system + "\n\nRespond with a single JSON object and nothing else.",
        thinking={"type": "adaptive"},
        output_config={"effort": effort or DEFAULT_EFFORT},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # re-runs on a fallback model if a safety classifier declines
        messages=[{"role": "user", "content": user}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Claude's answer was cut off; try fewer or shorter sources")
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("Claude did not return JSON")
    return json.loads(m.group(0))
