from pathlib import Path

from bdos import config
from bdos.services import outreach as out
from bdos.services import relationships as rel
from bdos.skills import (campaign_review, company_research, executive_discovery, follow_up,
                         meeting_preparation, outreach_personalization, prospect_qualification)
from tests.conftest import SRC

TEXT = ("Demo Bank Limited is one of the largest banks with 500 branches across the country. "
        "In 2025 the bank launched a cloud-based data platform to support analytics and AI use cases. "
        "The weather in the city was pleasant during the annual general meeting this year. "
        "The board appointed Jane Example as Chief Data Officer to lead the data strategy. "
        "Leadership: Test Person, Chief Information Officer. Alex Sample - Chief Financial Officer.")


def test_company_research_quotes_sources(db, company):
    r = company_research.run(db, company, [{"url": SRC, "text": TEXT}])
    assert r["mode"] == "template" and r["created"]
    ev = db.query("SELECT * FROM evidence WHERE entity_type='company' AND entity_id=?", (company,))
    assert all(e["status"] == "suggested" for e in ev)
    assert all(e["claim"] in " ".join(TEXT.split()) for e in ev)
    assert not any("weather" in e["claim"] for e in ev)


def test_company_research_rejects_linkedin_sources(db, company):
    import pytest
    with pytest.raises(ValueError):
        company_research.run(db, company, [{"url": "https://www.linkedin.com/company/x", "text": TEXT}])


def test_executive_discovery_only_grounded_names(db, company):
    r = executive_discovery.run(db.get("companies", company), [{"url": SRC, "text": TEXT}])
    names = {c["full_name"] for c in r["candidates"]}
    assert "Test Person" in names and "Alex Sample" in names
    for c in r["candidates"]:
        assert c["full_name"] in TEXT and c["source_url"] == SRC and "linkedin" not in str(c).lower()


def test_qualification_explains_gaps(db, company):
    r = prospect_qualification.run(db, company)
    assert r["tier"] == "Unverified" and r["next_research"]


def test_outreach_note_under_limit_and_compliant(db, evidenced, exec_id):
    for objective in ("consulting", "job"):
        r = outreach_personalization.run(db, exec_id, "linkedin_note", objective=objective)
        assert r["char_count"] <= config.LINKEDIN_NOTE_LIMIT
        assert r["compliance"]["ok"], r["compliance"]
        assert "reqify" not in r["body"].lower()
        assert r["evidence_ids"]


def test_outreach_email_compliant(db, evidenced, exec_id):
    r = outreach_personalization.run(db, exec_id, "email")
    assert r["subject"] and r["compliance"]["ok"], r["compliance"]
    assert "cloud data platform" in r["body"]


def test_long_name_still_under_limit(db, evidenced):
    from bdos.services import prospects
    eid = prospects.create_executive(db, evidenced, "Bartholomew Maximilian Featherstonehaugh-Worthington",
                                     "Chief Executive Officer", SRC, function="CEO")
    db.update("companies", evidenced, {"name": "Demo Bank International Holdings and Investments"})
    r = outreach_personalization.run(db, eid, "linkedin_note")
    assert r["char_count"] <= config.LINKEDIN_NOTE_LIMIT


def test_follow_up_flow(db, evidenced, exec_id):
    assert follow_up.run(db, exec_id)["skip"]
    d = outreach_personalization.run(db, exec_id, "email")
    oid = out.create_draft(db, exec_id, "email", d["body"], subject=d["subject"], evidence_ids=d["evidence_ids"])
    out.approve(db, oid)
    out.mark_sent(db, oid)
    f = follow_up.run(db, exec_id)
    assert not f["skip"] and f["touch_number"] == 2


def test_meeting_brief(db, evidenced, exec_id):
    mid = rel.schedule_meeting(db, exec_id, "2027-01-10T11:00")
    brief = meeting_preparation.run(db, exec_id, mid)
    assert "Discovery questions" in brief and "SBP" in brief
    assert db.get("meetings", mid)["brief_md"] == brief


def test_campaign_review(db, evidenced):
    md = campaign_review.run(db)
    assert "Weekly campaign review" in md


def test_prompts_have_versions():
    for p in Path(config.ROOT / "bdos" / "skills" / "prompts").glob("*.md"):
        assert p.read_text().startswith("# version:")
