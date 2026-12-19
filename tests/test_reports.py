from datetime import date

from bdos.services import outreach as out
from bdos.services import relationships as rel
from bdos.services import reports
from bdos.services.scoring import score_company


def test_daily_actions(db, evidenced, exec_id):
    out.create_draft(db, exec_id, "linkedin_note", "Hi Test, would value connecting.", evidence_ids=[1])
    d = reports.daily_actions(db)
    assert len(d["pending_approvals"]) == 1


def test_weekly_report_counts(db, evidenced, exec_id):
    oid = out.create_draft(db, exec_id, "email", "Dear Test, hello.", subject="Hello", evidence_ids=[1])
    out.approve(db, oid)
    out.mark_sent(db, oid, sent_on=date.today())
    out.mark_replied(db, oid, "Yes, let's talk", replied_on=date.today())
    r = reports.weekly_report(db)
    assert r["metrics"]["sent"] == 1 and r["metrics"]["replies"] == 1
    assert r["metrics"]["reply_rate_pct"] == 100.0


def test_opportunity_and_proposal(db, evidenced, exec_id):
    opp = rel.create_opportunity(db, evidenced, "consulting", "Data strategy review",
                                 primary_executive_id=exec_id, value_pkr=5_000_000)
    pid = rel.create_proposal(db, opp, "Data strategy review v1", fee_pkr=5_000_000)
    assert db.get("opportunities", opp)["stage"] == "proposal"
    rel.set_proposal_status(db, pid, "accepted")
    assert db.get("opportunities", opp)["stage"] == "won"
    assert rel.create_proposal(db, opp, "v2") and db.scalar(
        "SELECT MAX(version) FROM proposals WHERE opportunity_id=?", (opp,)) == 2


def test_csv_import(db):
    from bdos.services import importer
    csv_c = ("name,website,industry,city,ownership,size_band,notes,evidence_claim,evidence_url,evidence_category\n"
             "Demo Foods Ltd,https://demofoods.example.com,FMCG,Lahore,group,,,"
             "Demo Foods opened a new plant.,https://example.com/news,scale\n"
             "Demo Foods Limited,,FMCG,Lahore,,,,,,\n")
    r = importer.import_companies(db, csv_c)
    assert r["created"] == 1 and len(r["duplicates"]) == 1
    csv_e = ("company_name,full_name,title,function,source_url,linkedin_url,email,relationship,notes\n"
             "Demo Foods,Sample Leader,Chief Executive Officer,CEO,https://example.com/team,,,cold,\n"
             "Demo Foods,No Source,CFO,CFO,,,,cold,\n")
    r2 = importer.import_executives(db, csv_e)
    assert r2["created"] == 1 and len(r2["errors"]) == 1
