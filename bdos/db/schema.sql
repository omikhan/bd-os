-- Portable SQL: runs on SQLite today and PostgreSQL later (replace INTEGER PRIMARY KEY
-- AUTOINCREMENT with BIGSERIAL / GENERATED AS IDENTITY in the PostgreSQL migration).

CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    company_key TEXT NOT NULL UNIQUE,
    legal_name TEXT,
    domain TEXT UNIQUE,
    website TEXT,
    industry TEXT,
    city TEXT,
    hq_country TEXT DEFAULT 'Pakistan',
    size_band TEXT,
    ownership TEXT,              -- listed, group, mnc, private, state
    status TEXT NOT NULL DEFAULT 'prospect',  -- prospect, active, client, parked
    tier TEXT,
    score INTEGER,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS executives (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    full_name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    title TEXT NOT NULL,
    function TEXT,
    seniority TEXT,
    city TEXT,
    linkedin_url TEXT UNIQUE,
    email TEXT UNIQUE,
    email_status TEXT DEFAULT 'unknown',  -- unknown, published, verified, bounced
    relationship TEXT DEFAULT 'cold',     -- cold, warm_intro, known, former_colleague
    verified INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL,
    do_not_contact INTEGER NOT NULL DEFAULT 0,
    paused_until TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (company_id, name_key)
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,          -- company, executive, opportunity
    entity_id INTEGER NOT NULL,
    claim TEXT NOT NULL,
    claim_hash TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    source_url TEXT NOT NULL,
    source_type TEXT,
    published_date TEXT,
    captured_at TEXT NOT NULL,
    confidence TEXT DEFAULT 'medium',
    status TEXT NOT NULL DEFAULT 'suggested',  -- suggested, confirmed, rejected
    origin TEXT NOT NULL DEFAULT 'manual',     -- manual, skill:<name>
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (entity_type, entity_id, claim_hash, source_url)
);

CREATE TABLE IF NOT EXISTS scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    total INTEGER NOT NULL,
    tier TEXT NOT NULL,
    breakdown_json TEXT NOT NULL,
    model_version TEXT NOT NULL,
    scored_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    objective TEXT NOT NULL,     -- job, consulting, reqify
    target_cities TEXT,
    target_industries TEXT,
    start_date TEXT,
    end_date TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS outreach (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    executive_id INTEGER NOT NULL REFERENCES executives(id),
    campaign_id INTEGER REFERENCES campaigns(id),
    channel TEXT NOT NULL,       -- linkedin_note, linkedin_message, email
    purpose TEXT NOT NULL,       -- intro, follow_up, meeting_request, thank_you
    touch_number INTEGER NOT NULL DEFAULT 1,
    subject TEXT,
    body TEXT NOT NULL,
    char_count INTEGER NOT NULL,
    evidence_ids TEXT,           -- JSON list
    compliance_json TEXT,
    status TEXT NOT NULL DEFAULT 'pending',  -- draft, pending, approved, rejected, sent, replied
    dedup_key TEXT NOT NULL,
    approved_text_hash TEXT,
    approved_at TEXT,
    sent_at TEXT,
    generated_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_outreach_dedup
    ON outreach(dedup_key) WHERE status <> 'rejected' AND archived_at IS NULL;

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    outreach_id INTEGER NOT NULL REFERENCES outreach(id),
    decision TEXT NOT NULL,      -- approved, edited_approved, rejected
    reviewer TEXT NOT NULL,
    reason TEXT,
    text_hash TEXT NOT NULL,
    decided_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    executive_id INTEGER REFERENCES executives(id),
    company_id INTEGER REFERENCES companies(id),
    outreach_id INTEGER REFERENCES outreach(id),
    channel TEXT NOT NULL,       -- linkedin, email, phone, meeting, event, other
    direction TEXT NOT NULL,     -- outbound, inbound
    occurred_at TEXT NOT NULL,
    summary TEXT NOT NULL,
    summary_hash TEXT NOT NULL,
    outcome TEXT,
    sentiment TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (executive_id, channel, occurred_at, summary_hash)
);

CREATE TABLE IF NOT EXISTS followups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    executive_id INTEGER REFERENCES executives(id),
    outreach_id INTEGER REFERENCES outreach(id),
    opportunity_id INTEGER REFERENCES opportunities(id),
    due_date TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',  -- open, done, skipped
    completed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    executive_id INTEGER REFERENCES executives(id),
    opportunity_id INTEGER REFERENCES opportunities(id),
    scheduled_at TEXT NOT NULL,
    location TEXT,
    agenda TEXT,
    brief_md TEXT,
    notes TEXT,
    outcome TEXT,
    status TEXT NOT NULL DEFAULT 'scheduled',  -- scheduled, held, cancelled
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    primary_executive_id INTEGER REFERENCES executives(id),
    type TEXT NOT NULL,          -- job, consulting, reqify_partner
    title TEXT NOT NULL,
    title_key TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'identified',
    value_pkr INTEGER,
    probability INTEGER,
    next_step TEXT,
    next_step_date TEXT,
    source_evidence_id INTEGER REFERENCES evidence(id),
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (company_id, type, title_key)
);

CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id),
    version INTEGER NOT NULL,
    title TEXT NOT NULL,
    scope TEXT,
    fee_pkr INTEGER,
    status TEXT NOT NULL DEFAULT 'draft',  -- draft, sent, accepted, declined
    sent_at TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    UNIQUE (opportunity_id, version)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    before_json TEXT,
    after_json TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_exec_company ON executives(company_id);
CREATE INDEX IF NOT EXISTS ix_evidence_entity ON evidence(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS ix_outreach_status ON outreach(status);
CREATE INDEX IF NOT EXISTS ix_followups_due ON followups(status, due_date);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log(entity_type, entity_id);

-- Paid/free-tier API consumption, used to keep within free quotas.
CREATE TABLE IF NOT EXISTS api_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    units INTEGER NOT NULL,
    period TEXT NOT NULL,        -- YYYY-MM (UTC)
    detail TEXT,
    over_quota_approved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_api_usage_period ON api_usage(provider, period);
