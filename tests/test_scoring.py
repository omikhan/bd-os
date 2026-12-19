from datetime import date

from bdos.services import prospects
from bdos.services.scoring import score_company
from tests.conftest import SRC


def test_no_evidence_means_unverified(db, company):
    r = score_company(db, company)
    assert r["tier"] == "Unverified"
    assert r["breakdown"]["geography"]["points"] == 0


def test_points_require_confirmed_evidence(db, company):
    prospects.add_evidence(db, "company", company, "Demo Bank is investing in AI analytics.", SRC,
                           category="investment", status="suggested")
    r = score_company(db, company)
    assert r["breakdown"]["investment"]["points"] == 0


def test_full_score(db, evidenced, exec_id):
    prospects.add_evidence(db, "company", evidenced, "Demo Bank announced a data lake rollout.", SRC + "#2",
                           category="investment")
    prospects.add_evidence(db, "company", evidenced, "Demo Bank appointed a new CEO.", SRC + "#3",
                           category="trigger", published_date="2026-10-01")
    prospects.add_evidence(db, "company", evidenced, "Demo Bank is listed on the PSX.", SRC + "#4", category="scale")
    prospects.add_evidence(db, "company", evidenced, "Demo Bank is hiring a Head of Data.", SRC + "#5",
                           category="opportunity")
    prospects.create_executive(db, evidenced, "Second Leader", "Chief Financial Officer", SRC, function="CFO")
    r = score_company(db, evidenced, today=date(2026, 12, 17))
    assert r["total"] == 100 and r["tier"] == "A"
    for k, v in r["breakdown"].items():
        if v["points"]:
            assert v["evidence_ids"], k
    assert db.get("companies", evidenced)["tier"] == "A"


def test_old_trigger_scores_partially(db, evidenced):
    prospects.add_evidence(db, "company", evidenced, "Demo Bank merged with another bank.", SRC + "#t",
                           category="trigger", published_date="2020-01-01")
    r = score_company(db, evidenced, today=date(2026, 12, 17))
    assert 0 < r["breakdown"]["trigger"]["points"] < 15
