"""Render every Streamlit page with seeded data and check for exceptions."""
import os
from pathlib import Path

import pytest

APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    path = tmp_path / "smoke.sqlite3"
    monkeypatch.setenv("BDOS_DB_PATH", str(path))
    import importlib
    from bdos import config
    importlib.reload(config)
    from bdos.db.connection import Database
    from bdos.services import outreach as out, prospects, relationships as rel
    from bdos.skills import outreach_personalization
    db = Database(path)
    src = "https://example.com/report"
    cid = prospects.create_company(db, "Demo Bank Limited", industry="Banking", city="Karachi")
    prospects.add_evidence(db, "company", cid, "Demo Bank launched a cloud data platform.", src, category="investment")
    prospects.add_evidence(db, "company", cid, "Demo Bank is investing in AI analytics.", src + "#2",
                           category="investment", status="suggested")
    eid = prospects.create_executive(db, cid, "Test Person", "Chief Information Officer", src, function="CIO",
                                     linkedin_url="https://www.linkedin.com/in/test-person-demo")
    d = outreach_personalization.run(db, eid, "linkedin_note")
    out.create_draft(db, eid, "linkedin_note", d["body"], evidence_ids=d["evidence_ids"])
    e = outreach_personalization.run(db, eid, "email")
    oid = out.create_draft(db, eid, "email", e["body"], subject=e["subject"], evidence_ids=e["evidence_ids"])
    out.approve(db, oid)
    rel.schedule_meeting(db, eid, "2030-01-10T11:00")
    rel.create_opportunity(db, cid, "consulting", "Data strategy review")
    db.close()
    yield path
    importlib.reload(config)


def test_all_pages_render(seeded):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    pages = at.sidebar.radio[0].options
    for p in pages:
        at.sidebar.radio[0].set_value(p).run()
        assert not at.exception, (p, at.exception)


def test_dashboard_and_approve_click(seeded):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=30).run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Pending approvals"] == "1" and metrics["Approved, ready to send"] == "1"
    at.sidebar.radio[0].set_value("Approval queue").run()
    approve = [b for b in at.button if b.label == "Approve"][0]
    approve.click().run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Dashboard").run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Pending approvals"] == "0" and metrics["Approved, ready to send"] == "2"
