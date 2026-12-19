# Executive Outreach & BD OS

A local-first system for finding senior executive roles, generating enterprise data and AI
consulting leads, building C-suite relationships, and identifying future Reqify design partners
in Karachi, Lahore and Islamabad.

Design doc: requirements, architecture, schema, workflows and phased plan are in the project's
"Executive Outreach & BD OS: design and MVP plan" doc.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app/streamlit_app.py                      # opens http://localhost:8501
python -m pytest -q                                     # 63 tests
```

The database is created at `data/bdos.sqlite3` on first run.

## Daily workflow

1. **Companies**: add target companies (or import `templates/companies_template.csv`). Duplicates are blocked.
2. **Research & evidence**: paste text from permitted public sources, each starting with `URL: https://...`.
   The research skill quotes relevant sentences as *suggested* evidence; confirm or reject each one.
3. **Executives**: add leaders with a source URL proving name and title. Paste their LinkedIn URL yourself.
4. **Companies → Re-score**: scores only count confirmed evidence; tiers A/B/C/D or Unverified.
5. **Outreach studio**: generate a LinkedIn note (under 300 characters) or email, then submit it for approval.
6. **Approval queue**: edit, approve or reject. Compliance checks block Reqify in first touch, deficit
   language, placeholders, over-length notes and do-not-contact people.
7. **Send & track**: open the LinkedIn profile, paste the copy-ready note yourself, click *Mark sent*.
   A follow-up is scheduled automatically (+5 then +12 business days; paused after 3 touches with no reply).
8. **Meetings**: schedule, generate a brief with discovery questions, record the outcome.
9. **Pipeline**: track job, consulting and Reqify-partner opportunities and proposal versions.
10. **Dashboard / Reports**: daily actions and the weekly campaign review (Markdown and CSV export).

## Controls

| Control | Where it is enforced |
|---|---|
| No fabricated people, links or initiatives | `services/prospects.py` (source URL required), skill grounding checks in `skills/base.py` |
| No LinkedIn scraping or automation | No LinkedIn network code; `tests/test_controls.py` fails if any appears |
| Approval before any send | `services/outreach.py` state machine + approval text hash; `adapters/email.py:send_approved` |
| Positioning rules | `services/compliance.py` |
| Secure credentials | `adapters/secrets.py` (OS keyring or env); nothing secret in SQLite |
| Audit trail | `audit_log` table, written by every insert/update in `db/connection.py` |
| Deduplication | Unique keys in `db/schema.sql` + near-duplicate merge in Data & audit |

## Skills (Claude)

`bdos/skills/`: `company_research`, `executive_discovery`, `prospect_qualification`,
`outreach_personalization`, `follow_up`, `meeting_preparation`, `campaign_review`.

Claude (`claude-opus-5-5`) is the default engine for research, executive discovery, outreach,
follow-ups and meeting hypotheses. Every Claude output passes the same guards as template output:
claims must be quoted from a supplied source URL, names must appear verbatim in a source, evidence ids
must exist, and drafts go through compliance checks and the approval queue. If Claude is not
configured, every skill falls back to offline template mode.

Set up Claude once:

```bash
pip install anthropic
ant auth login            # or store an API key:
python -c "from bdos.adapters.secrets import set_secret; set_secret('ANTHROPIC_API_KEY', 'sk-ant-...')"
```

Optional: `BDOS_LLM_MODEL` (default `claude-opus-5-5`), `BDOS_LLM_EFFORT` (default `medium`).
Prompts live in `bdos/skills/prompts/` and are versioned.

## Web search (free)

Default provider: **Tavily** — free tier of 1,000 searches a month, no credit card. Sign up at
tavily.com, then store the key:

```bash
python -c "from bdos.adapters.secrets import set_secret; set_secret('TAVILY_API_KEY', 'tvly-...')"
```

Never paste API keys into chat, email or the repository. Keep them in the OS keyring (above) or in
a local `.env` file, which git ignores.

**Free-tier guard:** every search is counted in the `api_usage` table. The app stops at 980 of
Tavily's 1,000 monthly credits (a margin of 20) and refuses further searches that month unless you
tick an explicit approval for that one search. The counter resets on the 1st (UTC). It only counts
searches made by this app, so check Tavily's dashboard if you use the key elsewhere. Adjust with
`BDOS_TAVILY_MONTHLY_CREDITS` and `BDOS_SEARCH_SAFETY_MARGIN`.

Use it from **Research & evidence → Web search**: pick a suggested query, tick the useful results, and
extract evidence. Tavily returns page text, so Claude can quote claims directly from it. LinkedIn is
excluded from every query and filtered from every result.

Alternative: **Brave Search API** (`BDOS_SEARCH_PROVIDER=brave`, key `BRAVE_API_KEY`; $5 free monthly
credit, card required, snippets only). To add another provider, subclass `SearchProvider` in
`bdos/adapters/search.py` and register it in `PROVIDERS`.

## Layout

```
bdos/db/         schema.sql, connection.py (Database + audit)
bdos/services/   prospects, scoring, compliance, outreach, followups, relationships, reports, research, importer
bdos/skills/     seven skills + prompts/
bdos/adapters/   llm (Claude), secrets, search (Tavily/Brave), email (Phase 4), sheets (Phase 5)
app/             streamlit_app.py
tests/           pytest suite incl. Streamlit smoke tests
```

## Moving to PostgreSQL later

All SQL goes through `bdos/db/connection.py`. Swap the connection for psycopg, change
`INTEGER PRIMARY KEY AUTOINCREMENT` to identity columns in `schema.sql`, and use `%s` placeholders.
