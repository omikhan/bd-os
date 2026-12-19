"""Configuration: paths, targeting and scoring weights.

Secrets are never stored here. See bdos/adapters/secrets.py.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("BDOS_DB_PATH", ROOT / "data" / "bdos.sqlite3"))
ACTOR = os.environ.get("BDOS_ACTOR", "omair")

# Targeting, in priority order.
TARGET_CITIES = ["Karachi", "Lahore", "Islamabad"]
CITY_POINTS = {"karachi": 15, "lahore": 11, "islamabad": 9, "rawalpindi": 9}
OTHER_PK_CITY_POINTS = 4

TARGET_INDUSTRIES = [
    "Banking", "FMCG", "Pharmaceuticals", "Textiles", "Manufacturing",
    "Energy", "Utilities", "Logistics", "Conglomerate",
]
INDUSTRY_POINTS = {"banking": 15, "conglomerate": 15}
DEFAULT_TARGET_INDUSTRY_POINTS = 12

EXEC_FUNCTIONS = ["CEO", "CIO", "CFO", "CDO", "CTO", "COO", "Transformation", "Other"]
C_LEVEL = {"CEO", "CIO", "CFO", "CDO", "CTO", "COO"}

# Scoring weights (max points per criterion). Tune here; total must be 100.
SCORING_MODEL_VERSION = "v1"
WEIGHTS = {
    "geography": 15,
    "industry": 15,
    "scale": 10,
    "investment": 20,
    "trigger": 15,
    "exec_access": 15,
    "opportunity": 10,
}
TIERS = [(75, "A"), (55, "B"), (35, "C"), (0, "D")]

EVIDENCE_CATEGORIES = ["general", "investment", "trigger", "scale", "opportunity", "leadership"]
SOURCE_TYPES = [
    "company_website", "annual_report", "psx_filing", "press_release", "news",
    "job_post", "regulator", "conference", "linkedin_profile_manual", "other",
]

# Outreach rules.
LINKEDIN_NOTE_LIMIT = 300
FOLLOWUP_OFFSETS_BUSINESS_DAYS = [5, 12]
MAX_TOUCHES_WITHOUT_REPLY = 3
PAUSE_DAYS_AFTER_MAX_TOUCHES = 60

# Positioning used by skills.
ADVISOR_PROFILE = {
    "name": os.environ.get("BDOS_ADVISOR_NAME", "Omair"),
    "headline": "Enterprise data and AI transformation advisor",
    "experience": (
        "20+ years in enterprise data and AI, including Chief Data Officer and data "
        "leadership roles in banking and the public sector"
    ),
}

# Free-tier quotas for search providers (credits per calendar month, UTC).
# The app refuses to go past these unless you explicitly approve each search.
SEARCH_MONTHLY_FREE_CREDITS = {
    "tavily": int(os.environ.get("BDOS_TAVILY_MONTHLY_CREDITS", "1000")),
    "brave": int(os.environ.get("BDOS_BRAVE_MONTHLY_QUERIES", "1000")),
}
SEARCH_SAFETY_MARGIN = int(os.environ.get("BDOS_SEARCH_SAFETY_MARGIN", "20"))
SEARCH_WARN_AT_PCT = 80
