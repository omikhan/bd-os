"""Guards for the hard controls: no LinkedIn automation, no secrets in the DB."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = [p for p in list((ROOT / "bdos").rglob("*.py")) + list((ROOT / "app").rglob("*.py"))]


def test_no_linkedin_http_calls():
    bad = re.compile(r"(requests|httpx|urllib\.request|aiohttp|selenium|playwright)[^\n]*linkedin", re.I)
    for p in CODE:
        assert not bad.search(p.read_text()), f"LinkedIn network access in {p}"


def test_no_browser_automation_libraries():
    for p in CODE:
        t = p.read_text()
        assert "import selenium" not in t and "from selenium" not in t
        assert "import playwright" not in t and "from playwright" not in t


def test_schema_has_no_secret_columns():
    schema = (ROOT / "bdos" / "db" / "schema.sql").read_text().lower()
    for word in ("password", "api_key", "token", "secret"):
        assert word not in schema


def test_gitignore_excludes_secrets_and_db():
    gi = (ROOT / ".gitignore").read_text()
    assert ".env" in gi and "data/" in gi
