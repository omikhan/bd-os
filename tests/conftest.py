import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["BDOS_LLM_DISABLED"] = "1"

from bdos.db.connection import Database  # noqa: E402
from bdos.services import prospects  # noqa: E402

# Test fixtures use obviously fictional organisations and people on example.com.
SRC = "https://example.com/annual-report-2025"


@pytest.fixture
def db():
    d = Database(":memory:", actor="test")
    yield d
    d.close()


@pytest.fixture
def company(db):
    return prospects.create_company(db, "Demo Bank Limited", website="https://www.demobank.example.com",
                                    industry="Banking", city="Karachi", ownership="listed")


@pytest.fixture
def exec_id(db, company):
    return prospects.create_executive(
        db, company, "Test Person", "Chief Information Officer", SRC, function="CIO",
        linkedin_url="https://www.linkedin.com/in/test-person-demo/", email="test.person@example.com")


@pytest.fixture
def evidenced(db, company, exec_id):
    prospects.add_evidence(db, "company", company, "Demo Bank launched a cloud data platform programme in 2025.",
                           SRC, category="investment", published_date="2025-11-01")
    return company
