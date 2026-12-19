import pytest

from bdos.db.connection import DuplicateError
from bdos.services import prospects
from tests.conftest import SRC


def test_company_dedup_by_normalised_name(db, company):
    with pytest.raises(DuplicateError):
        prospects.create_company(db, "Demo Bank Ltd.")
    with pytest.raises(DuplicateError):
        prospects.create_company(db, "DEMO BANK (Pvt) Limited")


def test_company_dedup_by_domain(db, company):
    with pytest.raises(DuplicateError):
        prospects.create_company(db, "Totally Different Name", domain="demobank.example.com")


def test_executive_requires_source_url(db, company):
    with pytest.raises(ValueError):
        prospects.create_executive(db, company, "Someone Else", "CEO", "")
    with pytest.raises(ValueError):
        prospects.create_executive(db, company, "Someone Else", "CEO", "not a url")


def test_executive_source_becomes_confirmed_evidence(db, exec_id):
    ev = db.query("SELECT * FROM evidence WHERE entity_type='executive' AND entity_id=?", (exec_id,))
    assert len(ev) == 1 and ev[0]["status"] == "confirmed" and ev[0]["source_url"] == SRC


def test_executive_dedup(db, company, exec_id):
    with pytest.raises(DuplicateError):
        prospects.create_executive(db, company, "Mr. Test Person", "CIO", SRC)
    with pytest.raises(DuplicateError):
        prospects.create_executive(db, company, "Other Name", "CFO", SRC,
                                   linkedin_url="https://linkedin.com/in/Test-Person-Demo")
    with pytest.raises(DuplicateError):
        prospects.create_executive(db, company, "Other Name", "CFO", SRC, email="TEST.person@example.com")


def test_linkedin_url_validated_not_fetched(db, company):
    with pytest.raises(ValueError):
        prospects.create_executive(db, company, "A Person", "CFO", SRC,
                                   linkedin_url="https://www.linkedin.com/company/demo")


def test_evidence_requires_url(db, company):
    with pytest.raises(ValueError):
        prospects.add_evidence(db, "company", company, "Some claim", "")


def test_audit_log_records_writes(db, company):
    rows = db.query("SELECT * FROM audit_log WHERE entity_type='companies' AND entity_id=?", (company,))
    assert rows and rows[0]["action"] == "create" and rows[0]["actor"] == "test"


def test_near_duplicates_and_merge(db, company):
    other = prospects.create_company(db, "Demo Bnk", industry="Banking", city="Karachi")
    pairs = prospects.near_duplicate_companies(db, threshold=0.85)
    assert any({a["id"], b["id"]} == {company, other} for a, b, _ in pairs)
    prospects.merge_companies(db, company, other)
    assert db.get("companies", other)["archived_at"] is not None
