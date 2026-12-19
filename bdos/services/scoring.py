"""Evidence-based prospect qualification.

Points are only awarded when confirmed evidence (or a verified executive record
backed by a source URL) supports the criterion. Each criterion in the breakdown
lists the evidence ids that justify it.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from bdos import config
from bdos.db.connection import Database, utcnow
from bdos.services.prospects import company_evidence


def _recent(published: str | None, days: int = 365, today: date | None = None) -> bool:
    if not published:
        return False
    try:
        d = datetime.fromisoformat(published[:10]).date()
    except ValueError:
        return False
    return d >= (today or date.today()) - timedelta(days=days)


def tier_for(total: int, has_evidence: bool) -> str:
    if not has_evidence:
        return "Unverified"
    for threshold, tier in config.TIERS:
        if total >= threshold:
            return tier
    return "D"


def score_company(db: Database, company_id: int, today: date | None = None, persist: bool = True) -> dict:
    company = db.get("companies", company_id)
    if company is None:
        raise KeyError(f"Company {company_id} not found")
    ev = company_evidence(db, company_id, status="confirmed")
    company_ev = [e for e in ev if e["entity_type"] == "company"]
    by_cat: dict[str, list[dict]] = {}
    for e in ev:
        by_cat.setdefault(e["category"], []).append(e)
    w = config.WEIGHTS
    bd: dict[str, dict] = {}

    # Geography and industry come from the company record but only count once
    # at least one confirmed company-level source exists.
    has_company_source = bool(company_ev)
    city = (company["city"] or "").strip().lower()
    geo = config.CITY_POINTS.get(city, config.OTHER_PK_CITY_POINTS if city else 0)
    bd["geography"] = {"points": min(geo, w["geography"]) if has_company_source else 0,
                       "max": w["geography"], "why": company["city"] or "city unknown",
                       "evidence_ids": [company_ev[0]["id"]] if has_company_source else []}

    ind = (company["industry"] or "").strip().lower()
    target = {i.lower() for i in config.TARGET_INDUSTRIES}
    ind_pts = config.INDUSTRY_POINTS.get(ind, config.DEFAULT_TARGET_INDUSTRY_POINTS if ind in target else 0)
    bd["industry"] = {"points": min(ind_pts, w["industry"]) if has_company_source else 0,
                      "max": w["industry"], "why": company["industry"] or "industry unknown",
                      "evidence_ids": [company_ev[0]["id"]] if has_company_source else []}

    scale_ev = by_cat.get("scale", [])
    scale_pts = w["scale"] if scale_ev else 0
    bd["scale"] = {"points": scale_pts, "max": w["scale"],
                   "why": "scale evidence" if scale_ev else "no scale evidence yet",
                   "evidence_ids": [e["id"] for e in scale_ev]}

    inv = by_cat.get("investment", [])
    inv_pts = 0 if not inv else (w["investment"] if len(inv) >= 2 else round(w["investment"] * 0.7))
    bd["investment"] = {"points": inv_pts, "max": w["investment"],
                        "why": f"{len(inv)} published data, AI or digital initiative(s)",
                        "evidence_ids": [e["id"] for e in inv]}

    trig = by_cat.get("trigger", [])
    recent = [e for e in trig if _recent(e["published_date"], today=today)]
    trig_pts = w["trigger"] if recent else (round(w["trigger"] * 0.45) if trig else 0)
    bd["trigger"] = {"points": trig_pts, "max": w["trigger"],
                     "why": f"{len(recent)} trigger event(s) in last 12 months, {len(trig)} total",
                     "evidence_ids": [e["id"] for e in (recent or trig)]}

    execs = db.query("SELECT * FROM executives WHERE company_id=? AND archived_at IS NULL "
                     "AND verified=1 AND do_not_contact=0", (company_id,))
    clevel = [e for e in execs if (e["function"] or "") in config.C_LEVEL or e["function"] == "Transformation"]
    warm = [e for e in execs if e["relationship"] in {"warm_intro", "known", "former_colleague"}]
    acc = 0
    if clevel:
        acc = round(w["exec_access"] * 2 / 3)
        if len(clevel) >= 2 or warm:
            acc = w["exec_access"]
    lead_ev = by_cat.get("leadership", [])
    bd["exec_access"] = {"points": acc, "max": w["exec_access"],
                         "why": f"{len(clevel)} verified senior leader(s), {len(warm)} warm",
                         "evidence_ids": [e["id"] for e in lead_ev]}

    opp = by_cat.get("opportunity", [])
    bd["opportunity"] = {"points": w["opportunity"] if opp else 0, "max": w["opportunity"],
                         "why": f"{len(opp)} opportunity signal(s)",
                         "evidence_ids": [e["id"] for e in opp]}

    total = sum(v["points"] for v in bd.values())
    tier = tier_for(total, has_evidence=bool(ev))
    gaps = [k for k, v in bd.items() if v["points"] == 0]
    result = {"company_id": company_id, "total": total, "tier": tier, "breakdown": bd,
              "gaps": gaps, "model_version": config.SCORING_MODEL_VERSION}
    if persist:
        db.insert("scores", {"entity_type": "company", "entity_id": company_id, "total": total,
                             "tier": tier, "breakdown_json": json.dumps(bd),
                             "model_version": config.SCORING_MODEL_VERSION, "scored_at": utcnow()})
        db.update("companies", company_id, {"score": total, "tier": tier}, action="score")
    return result


def rescore_all(db: Database) -> int:
    ids = [r["id"] for r in db.query("SELECT id FROM companies WHERE archived_at IS NULL")]
    for cid in ids:
        score_company(db, cid)
    return len(ids)
