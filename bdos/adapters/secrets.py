"""Credential access. Secrets come from the OS keyring or environment variables.

Secrets are never written to SQLite, logs, the audit trail or the repository.
Order of lookup: OS keyring (service 'bdos') -> environment variable -> .env file.
"""
from __future__ import annotations

import os
from pathlib import Path

from bdos import config

SERVICE = "bdos"


def _load_dotenv() -> dict[str, str]:
    path = config.ROOT / ".env"
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get_secret(name: str) -> str | None:
    try:
        import keyring  # optional dependency
        value = keyring.get_password(SERVICE, name)
        if value:
            return value
    except Exception:
        pass
    return os.environ.get(name) or _load_dotenv().get(name)


def set_secret(name: str, value: str) -> None:
    """Store a secret in the OS keyring (requires the 'keyring' package)."""
    import keyring
    keyring.set_password(SERVICE, name, value)


def has_secret(name: str) -> bool:
    return bool(get_secret(name))


def mask(value: str | None) -> str:
    if not value:
        return "(not set)"
    return value[:4] + "…" + value[-2:] if len(value) > 8 else "****"
