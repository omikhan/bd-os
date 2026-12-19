"""Executive Outreach & BD OS: Streamlit UI.

Run with:  streamlit run app/streamlit_app.py
The UI only calls services; it never touches SQL or external systems directly.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bdos import config  # noqa: E402
from bdos.adapters import llm, secrets  # noqa: E402
from bdos.adapters import search as search_adapter  # noqa: E402
from bdos.adapters.sheets import to_csv  # noqa: E402
from bdos.db.connection import Database, DuplicateError  # noqa: E402
from bdos.services import followups as fu  # noqa: E402
from bdos.services import importer, prospects, quota, reports, research  # noqa: E402
from bdos.services import outreach as out  # noqa: E402
from bdos.services import relationships as rel  # noqa: E402
from bdos.services.scoring import rescore_all  # noqa: E402
from bdos.skills import (campaign_review, company_research, executive_discovery, follow_up,  # noqa: E402
                         meeting_preparation, outreach_personalization, prospect_qualification)

st.set_page_config(page_title="BD OS", layout="wide")


@st.cache_resource
def get_db() -> Database:
    return Database()


db = get_db()


# ---- helpers -----------------------------------------------------------------
def df(rows: list[dict], cols: list[str] | None = None):
    if not rows:
        st.caption("Nothing here yet.")
        return
    frame = pd.DataFrame(rows)
    if cols:
        frame = frame[[c for c in cols if c in frame.columns]]
    st.dataframe(frame, use_container_width=True, hide_index=True)


def company_options() -> dict[str, int]:
    return {f"{c['name']} ({c['city'] or '?'})": c["id"] for c in prospects.list_companies(db)}


def exec_options() -> dict[str, int]:
    return {f"{e['full_name']}, {e['title']} - {e['company_name']}": e["id"]
            for e in prospects.list_executives(db)}


def run_safely(fn, *args, success: str | None = None, **kwargs):
    try:
        result = fn(*args, **kwargs)
        if success:
            st.success(success)
        return result
    except DuplicateError as e:
        st.warning(f"Duplicate blocked: {e}")
    except (ValueError, KeyError, out.ApprovalError) as e:
        st.error(str(e))
    return None


def parse_sources(raw: str) -> list[dict]:
    """Sources block format: a line 'URL: https://...' followed by pasted text, repeated."""
    sources, cur = [], None
    for line in raw.splitlines():
        if line.strip().lower().startswith("url:"):
            if cur:
                sources.append(cur)
            cur = {"url": line.split(":", 1)[1].strip(), "text": ""}
        elif cur is not None:
            cur["text"] += line + "\n"
    if cur:
        sources.append(cur)
    return sources


def compliance_box(comp: dict):
    for e in comp.get("errors", []):
        st.error(e)
    for w in comp.get("warnings", []):
        st.warning(w)
    if comp.get("ok") and not comp.get("warnings"):
        st.success("Passes all checks.")


# ---- pages -------------------------------------------------------------------
def page_dashboard():
    st.title("Today's actions")
    d = reports.daily_actions(db)
    c = st.columns(5)
    c[0].metric("Pending approvals", len(d["pending_approvals"]))
    c[1].metric("Approved, ready to send", len(d["ready_to_send"]))
    c[2].metric("Follow-ups due", len(d["followups_due"]))
    c[3].metric("Meetings (7 days)", len(d["meetings"]))
    c[4].metric("Tier A untouched", len(d["tier_a_untouched"]))
    st.subheader("Follow-ups due")
    df(d["followups_due"], ["due_date", "full_name", "company_name", "action"])
    st.subheader("Upcoming meetings")
    df(d["meetings"], ["scheduled_at", "full_name", "title", "company_name", "location"])
    st.subheader("Tier A companies with no outreach yet")
    df(d["tier_a_untouched"], ["name", "city", "industry", "score"])
    st.subheader("Opportunities needing a next step")
    df(d["opportunities_needing_action"], ["company_name", "title", "stage", "next_step", "next_step_date"])
    st.subheader("Companies to research")
    df(d["needs_research"], ["name", "city"])


def page_companies():
    st.title("Companies")
    with st.expander("Add company"):
        with st.form("add_company", clear_on_submit=True):
            name = st.text_input("Name *")
            website = st.text_input("Website (https://...)")
            c1, c2, c3 = st.columns(3)
            industry = c1.selectbox("Industry", [""] + config.TARGET_INDUSTRIES)
            city = c2.selectbox("City", [""] + config.TARGET_CITIES + ["Other"])
            ownership = c3.selectbox("Ownership", ["", "listed", "group", "mnc", "private", "state"])
            notes = st.text_area("Notes")
            if st.form_submit_button("Save"):
                run_safely(prospects.create_company, db, name, website=website or None,
                           industry=industry or None, city=city or None, ownership=ownership or None,
                           notes=notes or None, success="Company saved.")
    f1, f2, f3, f4 = st.columns(4)
    city = f1.selectbox("Filter city", [""] + config.TARGET_CITIES)
    ind = f2.selectbox("Filter industry", [""] + config.TARGET_INDUSTRIES)
    tier = f3.selectbox("Filter tier", ["", "A", "B", "C", "D", "Unverified"])
    q = f4.text_input("Search")
    rows = prospects.list_companies(db, city or None, ind or None, tier or None, q or None)
    df(rows, ["id", "name", "city", "industry", "ownership", "tier", "score", "website", "status"])
    if st.button("Re-score all companies"):
        st.success(f"Scored {rescore_all(db)} companies.")
    opts = company_options()
    if opts:
        sel = st.selectbox("Open company", list(opts))
        cid = opts[sel]
        r = prospect_qualification.run(db, cid)
        st.markdown(f"**Score {r['total']} / 100, tier {r['tier']}**")
        st.code(r["rationale"], language=None)
        if r["next_research"]:
            st.markdown("**Research next:**\n" + "\n".join(f"- {x}" for x in r["next_research"]))
        st.markdown("**Executives**")
        df(prospects.list_executives(db, cid), ["full_name", "title", "function", "relationship", "source_url"])
        st.markdown("**Interaction history**")
        df(rel.timeline(db, company_id=cid), ["occurred_at", "full_name", "direction", "channel", "summary"])


def page_executives():
    st.title("Executives")
    st.info("Every person needs a public source URL showing their name and title. LinkedIn profile links "
            "are pasted by you after checking the profile yourself; the app never visits LinkedIn.")
    opts = company_options()
    if not opts:
        st.warning("Add a company first.")
        return
    with st.expander("Add executive"):
        with st.form("add_exec", clear_on_submit=True):
            comp = st.selectbox("Company *", list(opts))
            c1, c2 = st.columns(2)
            name = c1.text_input("Full name *")
            title = c2.text_input("Title *")
            fn = c1.selectbox("Function", config.EXEC_FUNCTIONS)
            rel_ = c2.selectbox("Relationship", ["cold", "warm_intro", "known", "former_colleague"])
            source = st.text_input("Source URL proving name and title *")
            stype = st.selectbox("Source type", config.SOURCE_TYPES)
            li = st.text_input("LinkedIn profile URL (manual)")
            email = st.text_input("Email (only if published or provided)")
            if st.form_submit_button("Save"):
                run_safely(prospects.create_executive, db, opts[comp], name, title, source, function=fn,
                           relationship=rel_, linkedin_url=li or None, email=email or None,
                           source_type=stype, success="Executive saved.")
    rows = prospects.list_executives(db)
    df(rows, ["id", "full_name", "title", "function", "company_name", "company_city", "company_tier",
              "relationship", "linkedin_url", "email", "paused_until", "do_not_contact"])
    eopts = exec_options()
    if eopts:
        sel = st.selectbox("Open executive", list(eopts))
        eid = eopts[sel]
        ex = db.get("executives", eid)
        c1, c2, c3 = st.columns(3)
        if ex["linkedin_url"]:
            c1.link_button("Open LinkedIn profile", ex["linkedin_url"])
        c2.link_button("Open identity source", ex["source_url"])
        if c3.button("Toggle do-not-contact"):
            db.update("executives", eid, {"do_not_contact": 0 if ex["do_not_contact"] else 1})
            st.rerun()
        with st.form("log_interaction"):
            st.markdown("**Log an interaction**")
            ch = st.selectbox("Channel", ["linkedin", "email", "phone", "meeting", "event", "other"])
            direction = st.selectbox("Direction", ["outbound", "inbound"])
            when = st.date_input("Date", date.today())
            summary = st.text_area("Summary")
            outcome = st.text_input("Outcome")
            if st.form_submit_button("Log"):
                run_safely(rel.log_interaction, db, eid, ch, direction, summary,
                           occurred_at=when.isoformat(), outcome=outcome or None, success="Logged.")
        df(rel.timeline(db, executive_id=eid), ["occurred_at", "direction", "channel", "summary", "outcome"])


def page_research():
    st.title("Research and evidence")
    opts = company_options()
    if not opts:
        st.warning("Add a company first.")
        return
    cid = opts[st.selectbox("Company", list(opts))]
    company = db.get("companies", cid)
    tab0, tab1, tab2, tab3 = st.tabs(["Web search", "Add evidence", "Paste sources", "Find executives"])
    with tab0:
        provider = search_adapter.get_provider()
        if not provider.configured():
            st.info(f"Search provider '{provider.name}' needs an API key ({provider.key_name}). "
                    "Tavily's free tier gives 1,000 searches a month with no card. See Settings.")
        suggestions = search_adapter.company_queries(company)
        q = st.selectbox("Suggested query", suggestions)
        q = st.text_input("Query", q)
        c1, c2 = st.columns(2)
        recent = c1.selectbox("Recency", ["any", "last month", "last year"])
        limit = c2.slider("Results", 3, 15, 8)
        qs = quota.status(db, provider.name)
        if qs["limit"] is not None:
            st.progress(min(1.0, qs["used"] / qs["limit"]) if qs["limit"] else 1.0,
                        text=f"{provider.name}: {qs['used']} of {qs['limit']} free credits used this month "
                             f"(free tier {qs['free_total']}, safety margin {config.SEARCH_SAFETY_MARGIN})")
            if qs["warn"]:
                st.warning("You have used over 80% of this month's free search credits.")
        over_ok = False
        if qs["limit"] is not None and qs["remaining"] == 0:
            st.error("Free search credits for this month are used up. Searching now may be billed by the provider.")
            over_ok = st.checkbox("I approve going past the free tier for this one search", key="over_ok")
        if st.button("Search", disabled=not provider.configured()):
            days = {"any": None, "last month": 31, "last year": 365}[recent]
            try:
                st.session_state["search_results"] = research.search(db, q, company_id=cid, limit=limit,
                                                                     recent_days=days,
                                                                     approve_over_quota=over_ok)
            except quota.QuotaExceeded as e:
                st.error(str(e))
            except Exception as e:
                st.error(f"Search failed: {e}")
        results = st.session_state.get("search_results", [])
        picked = []
        for i, r in enumerate(results):
            if st.checkbox(f"{r.title}", key=f"sr{i}", value=True):
                picked.append(r)
            st.caption(f"{r.url}  \n{r.snippet[:300]}")
        if results:
            use_ai_s = st.checkbox("Use Claude to extract evidence", value=llm.available(),
                                   disabled=not llm.available(), key="sr_ai")
            if st.button("Extract evidence from selected results"):
                r = run_safely(research.research_from_results, db, cid, picked, prefer_llm=use_ai_s)
                if r:
                    st.success(f"{len(r['created'])} suggestions created ({r['mode']} mode); "
                               f"{len(r['dropped_ungrounded'])} ungrounded claims dropped. Review them below.")
    with tab1:
        with st.form("add_ev", clear_on_submit=True):
            claim = st.text_area("Claim (as stated by the source) *")
            url = st.text_input("Source URL *")
            c1, c2, c3 = st.columns(3)
            cat = c1.selectbox("Category", config.EVIDENCE_CATEGORIES)
            stype = c2.selectbox("Source type", config.SOURCE_TYPES)
            pub = c3.text_input("Published date (YYYY-MM-DD)")
            if st.form_submit_button("Save as confirmed"):
                run_safely(prospects.add_evidence, db, "company", cid, claim, url, category=cat,
                           source_type=stype, published_date=pub or None, success="Evidence saved.")
    with tab2:
        st.caption("Paste text from permitted public sources (annual reports, PSX filings, press releases, "
                   "company sites, news). Start each source with a line 'URL: https://...'. "
                   "Claims are quoted from your text and saved as suggestions for you to confirm.")
        raw = st.text_area("Sources", height=220, key="research_sources")
        use_ai = st.checkbox("Use Claude", value=llm.available(), disabled=not llm.available())
        if st.button("Extract evidence"):
            r = run_safely(company_research.run, db, cid, parse_sources(raw), prefer_llm=use_ai)
            if r:
                st.success(f"{len(r['created'])} suggestions created ({r['mode']} mode); "
                           f"{len(r['dropped_ungrounded'])} ungrounded claims dropped; {r['duplicates']} duplicates.")
    with tab3:
        raw2 = st.text_area("Leadership sources (same format)", height=180, key="exec_sources")
        if st.button("Find named leaders"):
            r = run_safely(executive_discovery.run, company, parse_sources(raw2))
            if r:
                st.session_state["exec_candidates"] = r["candidates"]
        for i, c in enumerate(st.session_state.get("exec_candidates", [])):
            cols = st.columns([4, 1])
            cols[0].markdown(f"**{c['full_name']}**, {c['title']} ({c['function']})  \nSource: {c['source_url']}")
            if cols[1].button("Add", key=f"addc{i}"):
                run_safely(prospects.create_executive, db, cid, c["full_name"], c["title"], c["source_url"],
                           function=c["function"], success="Added. Paste their LinkedIn URL on the Executives page.")
    st.subheader("Suggested evidence awaiting review")
    for e in prospects.company_evidence(db, cid, status="suggested"):
        cols = st.columns([6, 1, 1])
        cols[0].markdown(f"[{e['category']}] {e['claim']}  \n[{e['source_url']}]({e['source_url']})")
        if cols[1].button("Confirm", key=f"c{e['id']}"):
            prospects.set_evidence_status(db, e["id"], "confirmed"); st.rerun()
        if cols[2].button("Reject", key=f"r{e['id']}"):
            prospects.set_evidence_status(db, e["id"], "rejected"); st.rerun()
    st.subheader("Confirmed evidence")
    df(prospects.company_evidence(db, cid), ["id", "category", "claim", "source_url", "published_date", "origin"])


def page_studio():
    st.title("Outreach studio")
    eopts = exec_options()
    if not eopts:
        st.warning("Add an executive first.")
        return
    eid = eopts[st.selectbox("Executive", list(eopts))]
    camps = {c["name"]: c for c in db.query("SELECT * FROM campaigns WHERE archived_at IS NULL")}
    c1, c2, c3 = st.columns(3)
    camp_name = c1.selectbox("Campaign", ["(none)"] + list(camps))
    camp = camps.get(camp_name)
    objective = camp["objective"] if camp else c2.selectbox("Objective", ["consulting", "job", "reqify"])
    channel = c3.selectbox("Channel", out.CHANNELS)
    use_ai = st.checkbox("Use Claude", value=llm.available(), disabled=not llm.available())
    if st.button("Generate draft"):
        st.session_state["draft"] = run_safely(outreach_personalization.run, db, eid, channel,
                                               objective=objective, prefer_llm=use_ai)
    if st.button("Generate follow-up instead"):
        f = follow_up.run(db, eid, "email" if channel == "email" else "linkedin_message")
        if f["skip"]:
            st.info(f["reason"])
        else:
            st.session_state["draft"] = {**f, "compliance": {}, "purpose": "follow_up"}
    d = st.session_state.get("draft")
    if d:
        subject = st.text_input("Subject", d.get("subject") or "") if d["channel"] == "email" else None
        body = st.text_area("Body", d["body"], height=220)
        if d["channel"] == "linkedin_note":
            st.caption(f"{len(body)} / {config.LINKEDIN_NOTE_LIMIT} characters")
        compliance_box(d.get("compliance", {}))
        if st.button("Submit to approval queue"):
            oid = run_safely(out.create_draft, db, eid, d["channel"], body, subject=subject,
                             purpose=d.get("purpose", "intro"), campaign_id=camp["id"] if camp else None,
                             touch_number=d.get("touch_number"), evidence_ids=d.get("evidence_ids"),
                             generated_by=f"skill:{d.get('mode', 'follow_up')}")
            if oid:
                st.success(f"Draft #{oid} is waiting for approval.")
                st.session_state.pop("draft", None)
    with st.expander("Campaigns"):
        with st.form("camp", clear_on_submit=True):
            n = st.text_input("Name")
            o = st.selectbox("Objective", rel.OBJECTIVES)
            cities = st.multiselect("Cities", config.TARGET_CITIES, default=config.TARGET_CITIES)
            inds = st.multiselect("Industries", config.TARGET_INDUSTRIES)
            if st.form_submit_button("Create campaign"):
                run_safely(rel.create_campaign, db, n, o, target_cities=",".join(cities),
                           target_industries=",".join(inds), start_date=date.today().isoformat(),
                           success="Campaign created.")
        df(list(camps.values()), ["name", "objective", "target_cities", "target_industries", "status"])


def page_approvals():
    st.title("Approval queue")
    st.caption("Nothing is sent by the app. Approving locks the exact text; any later edit needs re-approval.")
    q = out.approval_queue(db)
    if not q:
        st.success("Queue is empty.")
    for o in q:
        comp = out.recheck(db, o["id"])
        with st.container(border=True):
            st.markdown(f"**#{o['id']} {o['channel']} / {o['purpose']} (touch {o['touch_number']})** to "
                        f"**{o['full_name']}**, {o['title']} at {o['company_name']} (tier {o['tier'] or '?'})")
            subj = st.text_input("Subject", o["subject"] or "", key=f"s{o['id']}") if o["channel"] == "email" else None
            body = st.text_area("Body", o["body"], key=f"b{o['id']}", height=180)
            if o["channel"] == "linkedin_note":
                st.caption(f"{len(body)} / {config.LINKEDIN_NOTE_LIMIT} characters")
            ev_ids = json.loads(o["evidence_ids"] or "[]")
            for eid in ev_ids:
                e = db.get("evidence", eid)
                if e:
                    st.caption(f"Evidence #{eid}: {e['claim']} ({e['source_url']})")
            compliance_box(comp)
            c1, c2, c3 = st.columns([1, 1, 3])
            if c1.button("Approve", key=f"a{o['id']}"):
                if run_safely(out.approve, db, o["id"], edited_body=body, edited_subject=subj):
                    st.rerun()
            reason = c3.text_input("Reason (for reject)", key=f"rr{o['id']}")
            if c2.button("Reject", key=f"r{o['id']}"):
                run_safely(out.reject, db, o["id"], reason or "no reason given")
                st.rerun()


def page_send():
    st.title("Send and track")
    st.caption("Send each approved message yourself, then mark it sent. LinkedIn requests are never automated.")
    for o in out.ready_to_send(db):
        with st.container(border=True):
            st.markdown(f"**#{o['id']} {o['channel']}** to **{o['full_name']}** at {o['company_name']}")
            if o["channel"] == "email":
                st.text(f"To: {o['email'] or '(no email on file)'}")
                st.code(o["subject"] or "", language=None)
            st.code(o["body"], language=None)
            c1, c2 = st.columns(2)
            if o["channel"].startswith("linkedin") and o["linkedin_url"]:
                c1.link_button("Open LinkedIn profile", o["linkedin_url"])
            if c2.button("Mark sent", key=f"ms{o['id']}"):
                run_safely(out.mark_sent, db, o["id"], success="Marked sent; follow-up scheduled.")
                st.rerun()
    st.subheader("Awaiting reply")
    sent = db.query("SELECT o.id, o.channel, o.sent_at, e.full_name, c.name AS company_name FROM outreach o "
                    "JOIN executives e ON e.id=o.executive_id JOIN companies c ON c.id=e.company_id "
                    "WHERE o.status='sent' ORDER BY o.sent_at DESC")
    df(sent)
    if sent:
        opts = {f"#{s['id']} {s['full_name']} ({s['channel']})": s["id"] for s in sent}
        with st.form("reply"):
            sel = st.selectbox("Outreach", list(opts))
            summary = st.text_area("Reply summary")
            sentiment = st.selectbox("Sentiment", ["positive", "neutral", "negative"])
            if st.form_submit_button("Mark replied"):
                run_safely(out.mark_replied, db, opts[sel], summary, sentiment, success="Reply logged.")


def page_followups():
    st.title("Follow-ups")
    due = fu.due(db)
    st.subheader("Due now")
    for f in due:
        cols = st.columns([5, 1, 1])
        cols[0].markdown(f"**{f['due_date']}** {f['full_name'] or ''} ({f['company_name'] or ''}): {f['action']}")
        if cols[1].button("Done", key=f"d{f['id']}"):
            fu.complete(db, f["id"]); st.rerun()
        if cols[2].button("Skip", key=f"k{f['id']}"):
            fu.complete(db, f["id"], "skipped"); st.rerun()
    if not due:
        st.caption("Nothing due.")
    st.subheader("Next 14 days")
    df(fu.upcoming(db, 14), ["due_date", "full_name", "company_name", "action"])
    eopts = exec_options()
    if eopts:
        with st.form("add_fu", clear_on_submit=True):
            sel = st.selectbox("Executive", list(eopts))
            when = st.date_input("Due", date.today())
            action = st.text_input("Action")
            if st.form_submit_button("Add reminder"):
                run_safely(fu.add_followup, db, when, action, executive_id=eopts[sel], success="Added.")


def page_meetings():
    st.title("Meetings")
    eopts = exec_options()
    if eopts:
        with st.form("meet", clear_on_submit=True):
            sel = st.selectbox("Executive", list(eopts))
            c1, c2 = st.columns(2)
            d = c1.date_input("Date", date.today())
            t = c2.time_input("Time", time(11, 0))
            loc = st.text_input("Location")
            agenda = st.text_area("Agenda")
            if st.form_submit_button("Schedule"):
                run_safely(rel.schedule_meeting, db, eopts[sel], datetime.combine(d, t).isoformat(timespec="minutes"),
                           location=loc or None, agenda=agenda or None, success="Scheduled.")
    meetings = rel.upcoming_meetings(db, date(2000, 1, 1))
    for m in meetings:
        with st.expander(f"{m['scheduled_at']}: {m['full_name']} ({m['company_name']})"):
            if st.button("Generate brief", key=f"br{m['id']}"):
                meeting_preparation.run(db, m["executive_id"], m["id"]); st.rerun()
            if m["brief_md"]:
                st.markdown(m["brief_md"])
                st.download_button("Download brief", m["brief_md"], file_name=f"brief_{m['id']}.md",
                                   key=f"dl{m['id']}")
            with st.form(f"held{m['id']}"):
                notes = st.text_area("Notes")
                outcome = st.text_input("Outcome / next step")
                if st.form_submit_button("Record as held"):
                    run_safely(rel.record_meeting_outcome, db, m["id"], notes, outcome); st.rerun()
    if not meetings:
        st.caption("No meetings scheduled.")


def page_pipeline():
    st.title("Opportunities and proposals")
    opts = company_options()
    if opts:
        with st.expander("New opportunity"):
            with st.form("opp", clear_on_submit=True):
                comp = st.selectbox("Company", list(opts))
                t = st.selectbox("Type", rel.OPP_TYPES)
                title = st.text_input("Title")
                c1, c2 = st.columns(2)
                value = c1.number_input("Value (PKR)", min_value=0, step=100000)
                prob = c2.slider("Probability %", 0, 100, 20)
                nxt = st.text_input("Next step")
                nxt_d = st.date_input("Next step date", date.today())
                if st.form_submit_button("Create"):
                    run_safely(rel.create_opportunity, db, opts[comp], t, title, value_pkr=int(value) or None,
                               probability=prob, next_step=nxt or None, next_step_date=nxt_d.isoformat(),
                               success="Opportunity created.")
    t = st.selectbox("Filter type", [""] + rel.OPP_TYPES)
    rows = rel.pipeline(db, t or None)
    df(rows, ["id", "company_name", "type", "title", "stage", "value_pkr", "probability", "next_step",
              "next_step_date", "contact"])
    if rows:
        o = {f"#{r['id']} {r['title']} ({r['company_name']})": r for r in rows}
        sel = o[st.selectbox("Opportunity", list(o))]
        c1, c2 = st.columns(2)
        stage = c1.selectbox("Move to stage", rel.OPP_STAGES, index=rel.OPP_STAGES.index(sel["stage"]))
        if c1.button("Update stage"):
            rel.move_stage(db, sel["id"], stage); st.rerun()
        with c2.form("prop", clear_on_submit=True):
            pt = st.text_input("Proposal title")
            scope = st.text_area("Scope")
            fee = st.number_input("Fee (PKR)", min_value=0, step=100000)
            if st.form_submit_button("Add proposal version"):
                run_safely(rel.create_proposal, db, sel["id"], pt, scope=scope, fee_pkr=int(fee) or None,
                           success="Proposal added.")
        props = db.query("SELECT * FROM proposals WHERE opportunity_id=? ORDER BY version", (sel["id"],))
        df(props, ["id", "version", "title", "fee_pkr", "status", "sent_at", "decided_at"])
        if props:
            p = {f"v{x['version']} {x['title']}": x["id"] for x in props}
            ps = st.selectbox("Proposal", list(p))
            st_ = st.selectbox("Set status", ["draft", "sent", "accepted", "declined"])
            if st.button("Update proposal"):
                rel.set_proposal_status(db, p[ps], st_); st.rerun()


def page_reports():
    st.title("Weekly campaign report")
    ws = st.date_input("Week starting", date.today())
    md = campaign_review.run(db, ws)
    st.markdown(md)
    st.download_button("Download report (Markdown)", md, file_name=f"weekly_{ws}.md")
    st.subheader("Exports")
    for name, sql in [("companies", "SELECT * FROM companies WHERE archived_at IS NULL"),
                      ("executives", "SELECT * FROM executives WHERE archived_at IS NULL"),
                      ("outreach", "SELECT * FROM outreach"),
                      ("opportunities", "SELECT * FROM opportunities WHERE archived_at IS NULL")]:
        st.download_button(f"Export {name} (CSV)", to_csv(db.query(sql)), file_name=f"{name}.csv", key=f"x{name}")


def page_data():
    st.title("Import, duplicates and audit")
    t1, t2, t3 = st.tabs(["Import CSV", "Duplicates", "Audit log"])
    with t1:
        st.caption("Templates are in the templates/ folder. Executives must include a source_url.")
        up = st.file_uploader("Companies CSV", type="csv", key="uc")
        if up and st.button("Import companies"):
            st.json(importer.import_companies(db, up.getvalue().decode("utf-8")))
        up2 = st.file_uploader("Executives CSV", type="csv", key="ue")
        if up2 and st.button("Import executives"):
            st.json(importer.import_executives(db, up2.getvalue().decode("utf-8")))
    with t2:
        for kind, pairs, merge in [("Companies", prospects.near_duplicate_companies(db), prospects.merge_companies),
                                   ("Executives", prospects.near_duplicate_executives(db), prospects.merge_executives)]:
            st.subheader(kind)
            if not pairs:
                st.caption("No near-duplicates found.")
            for a, b, s in pairs:
                la = a.get("name") or a.get("full_name")
                lb = b.get("name") or b.get("full_name")
                cols = st.columns([4, 1])
                cols[0].markdown(f"#{a['id']} **{la}** vs #{b['id']} **{lb}** (similarity {s})")
                if cols[1].button("Merge into first", key=f"m{kind}{a['id']}-{b['id']}"):
                    merge(db, a["id"], b["id"]); st.rerun()
    with t3:
        df(db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT 500"))


def page_settings():
    st.title("Settings and integrations")
    st.markdown("Secrets are read from the OS keyring or environment variables and are never stored in the database.")
    st.table(pd.DataFrame([
        {"Integration": "Claude (AI skills)", "Status": llm.status(),
         "Secret": secrets.mask(secrets.get_secret("ANTHROPIC_API_KEY"))},
        {"Integration": f"Search ({search_adapter.get_provider().name})",
         "Status": "ready" if search_adapter.get_provider().configured() else "needs API key",
         "Secret": secrets.mask(secrets.get_secret(search_adapter.get_provider().key_name or "")) if search_adapter.get_provider().key_name else ""},
        {"Integration": "Gmail", "Status": "Phase 4", "Secret": ""},
        {"Integration": "Google Sheets", "Status": "Phase 5 (CSV export now)", "Secret": ""},
        {"Integration": "Database", "Status": f"SQLite at {db.path}", "Secret": ""},
    ]))
    p = search_adapter.get_provider()
    qs = quota.status(db, p.name)
    if qs["limit"] is not None:
        st.markdown(f"**Search usage this month ({p.name})**: {qs['used']} of {qs['limit']} credits "
                    f"(free tier {qs['free_total']} minus a safety margin of {config.SEARCH_SAFETY_MARGIN}). "
                    "Searches past this are refused unless you approve each one.")
    st.markdown("**Scoring weights** (edit in `bdos/config.py`)")
    st.json(config.WEIGHTS)


PAGES = {
    "Dashboard": page_dashboard, "Companies": page_companies, "Executives": page_executives,
    "Research & evidence": page_research, "Outreach studio": page_studio,
    "Approval queue": page_approvals, "Send & track": page_send, "Follow-ups": page_followups,
    "Meetings": page_meetings, "Pipeline": page_pipeline, "Reports": page_reports,
    "Data & audit": page_data, "Settings": page_settings,
}
choice = st.sidebar.radio("BD OS", list(PAGES))
st.sidebar.caption("No LinkedIn automation. Nothing is sent without your approval.")
PAGES[choice]()
