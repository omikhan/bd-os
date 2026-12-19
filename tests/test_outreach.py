from datetime import date

import pytest

from bdos.db.connection import DuplicateError
from bdos.services import followups as fu
from bdos.services import outreach as out
from bdos.services.compliance import check_draft
from bdos.services.relationships import create_campaign


def test_linkedin_note_limit():
    r = check_draft("x " * 200, channel="linkedin_note", touch_number=1, objective="consulting",
                    evidence_ids=[1])
    assert not r["ok"] and any("300" in e for e in r["errors"])


def test_reqify_blocked_in_first_touch():
    r = check_draft("Hi, let me tell you about Reqify.", channel="linkedin_note", touch_number=1,
                    objective="consulting", evidence_ids=[1])
    assert not r["ok"]
    r2 = check_draft("Hi, let me tell you about Reqify.", channel="linkedin_note", touch_number=1,
                     objective="reqify", evidence_ids=[1])
    assert r2["ok"]


@pytest.mark.parametrize("phrase", ["your poor data quality", "low data maturity", "you are lagging"])
def test_deficit_language_blocked(phrase):
    r = check_draft(f"Hi, I noticed {phrase}.", channel="linkedin_note", touch_number=1,
                    objective="consulting", evidence_ids=[1])
    assert not r["ok"]


def test_placeholder_blocked():
    r = check_draft("Hi {first_name}, hello", channel="linkedin_note", touch_number=1, objective=None,
                    evidence_ids=[1])
    assert not r["ok"]


def test_approval_flow_and_hash_guard(db, exec_id):
    oid = out.create_draft(db, exec_id, "linkedin_note", "Hi Test, would value connecting.", evidence_ids=[1])
    with pytest.raises(out.ApprovalError):
        out.mark_sent(db, oid)  # not approved
    out.approve(db, oid)
    # Tampering with text after approval must block sending.
    db.conn.execute("UPDATE outreach SET body='changed' WHERE id=?", (oid,))
    db.conn.commit()
    with pytest.raises(out.ApprovalError):
        out.mark_sent(db, oid)


def test_edit_resets_to_pending(db, exec_id):
    oid = out.create_draft(db, exec_id, "linkedin_note", "Hi Test, would value connecting.", evidence_ids=[1])
    out.approve(db, oid)
    out.edit_draft(db, oid, "Hi Test, revised note.")
    assert db.get("outreach", oid)["status"] == "pending"


def test_approve_with_edit_records_decision(db, exec_id):
    oid = out.create_draft(db, exec_id, "linkedin_note", "Hi Test, would value connecting.", evidence_ids=[1])
    out.approve(db, oid, edited_body="Hi Test, I would value connecting.")
    a = db.query("SELECT * FROM approvals WHERE outreach_id=?", (oid,))
    assert a[-1]["decision"] == "edited_approved"
    assert db.get("outreach", oid)["status"] == "approved"


def test_noncompliant_cannot_be_approved(db, exec_id):
    oid = out.create_draft(db, exec_id, "linkedin_note", "Hi, Reqify can fix your poor data.", evidence_ids=[1])
    with pytest.raises(out.ApprovalError):
        out.approve(db, oid)


def test_outreach_dedup(db, exec_id):
    out.create_draft(db, exec_id, "linkedin_note", "Hi Test, one.", evidence_ids=[1])
    with pytest.raises(DuplicateError):
        out.create_draft(db, exec_id, "linkedin_note", "Hi Test, two.", evidence_ids=[1])


def test_rejected_allows_new_draft(db, exec_id):
    oid = out.create_draft(db, exec_id, "linkedin_note", "Hi Test, one.", evidence_ids=[1])
    out.reject(db, oid, "tone")
    out.create_draft(db, exec_id, "linkedin_note", "Hi Test, two.", evidence_ids=[1])


def test_send_logs_interaction_and_followup(db, exec_id):
    oid = out.create_draft(db, exec_id, "email", "Dear Test, hello.", subject="Hello", evidence_ids=[1])
    out.approve(db, oid)
    out.mark_sent(db, oid, sent_on=date(2026, 12, 17))  # Thursday
    inter = db.query("SELECT * FROM interactions WHERE outreach_id=?", (oid,))
    assert inter and inter[0]["direction"] == "outbound"
    f = db.query("SELECT * FROM followups WHERE outreach_id=?", (oid,))
    assert f[0]["due_date"] == "2026-12-24"  # +5 business days


def test_reply_closes_followups(db, exec_id):
    oid = out.create_draft(db, exec_id, "email", "Dear Test, hello.", subject="Hello", evidence_ids=[1])
    out.approve(db, oid)
    out.mark_sent(db, oid, sent_on=date(2026, 12, 17))
    out.mark_replied(db, oid, "Happy to talk in January", "positive", replied_on=date(2026, 12, 18))
    assert not db.query("SELECT * FROM followups WHERE executive_id=? AND status='open'", (exec_id,))
    assert db.get("outreach", oid)["status"] == "replied"


def test_pause_after_max_touches(db, exec_id):
    d = date(2026, 12, 1)
    for i in range(3):
        oid = out.create_draft(db, exec_id, "email", f"Dear Test, note {i}.", subject=f"S{i}",
                               purpose="intro" if i == 0 else "follow_up", evidence_ids=[1])
        out.approve(db, oid)
        out.mark_sent(db, oid, sent_on=d)
    assert db.get("executives", exec_id)["paused_until"] is not None
    with pytest.raises(out.ApprovalError):
        out.create_draft(db, exec_id, "email", "Dear Test, again.", subject="S", purpose="follow_up")


def test_business_days_skip_weekend():
    assert fu.add_business_days(date(2026, 12, 18), 1) == date(2026, 12, 21)  # Fri -> Mon


def test_do_not_contact_blocks_drafts(db, exec_id):
    db.update("executives", exec_id, {"do_not_contact": 1})
    with pytest.raises(out.ApprovalError):
        out.create_draft(db, exec_id, "email", "Dear Test", subject="x")


def test_campaign_objective_used_in_compliance(db, exec_id):
    cid = create_campaign(db, "Reqify partners", "reqify")
    oid = out.create_draft(db, exec_id, "linkedin_note", "Hi Test, I'm building Reqify.",
                           campaign_id=cid, evidence_ids=[1])
    out.approve(db, oid)
