-- 001_init.sql -- initial schema (docs/05 plus the CONTRACT-v1 additions:
-- platforms.manual_only, and indexes required by the queue/outbox scans).
-- The migration runner wraps this file in BEGIN IMMEDIATE/COMMIT and records
-- schema_version = 1 atomically; this file must not contain BEGIN/COMMIT.

CREATE TABLE schema_version (
    version INTEGER PRIMARY KEY,
    applied_at INTEGER NOT NULL
);

CREATE TABLE admins (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES admins(id),
    csrf_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX ix_sessions_exp ON sessions(expires_at);

CREATE TABLE platforms (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    region TEXT NOT NULL,
    unit TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    evidence TEXT NOT NULL,
    approval_ref TEXT,
    capability_json TEXT NOT NULL DEFAULT '[]',
    live_enabled INTEGER NOT NULL DEFAULT 0 CHECK (live_enabled IN (0, 1)),
    manual_only INTEGER NOT NULL DEFAULT 0 CHECK (manual_only IN (0, 1)),
    updated_at INTEGER NOT NULL
);

CREATE TABLE accounts (
    id TEXT PRIMARY KEY,
    platform_id TEXT NOT NULL REFERENCES platforms(id),
    label TEXT NOT NULL,
    remote_subject_hash TEXT,
    auth_status TEXT NOT NULL DEFAULT 'UNCONFIGURED'
        CHECK (auth_status IN ('UNCONFIGURED', 'VALID', 'EXPIRED', 'REVOKED', 'REVIEW')),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    live_enabled INTEGER NOT NULL DEFAULT 0 CHECK (live_enabled IN (0, 1)),
    eligibility TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (eligibility IN ('UNKNOWN', 'ELIGIBLE', 'INELIGIBLE', 'INACTIVE')),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    archived_at INTEGER,
    UNIQUE (platform_id, remote_subject_hash)
);
CREATE INDEX ix_accounts_platform ON accounts(platform_id, archived_at);

CREATE TABLE credentials (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    key_id TEXT NOT NULL,
    ciphertext BLOB NOT NULL,
    format TEXT NOT NULL,
    expires_at INTEGER,
    version INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL
);

CREATE TABLE schedules (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    timezone TEXT NOT NULL,
    local_time TEXT NOT NULL,
    fallback_time TEXT,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    updated_at INTEGER NOT NULL
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    operation TEXT NOT NULL CHECK (operation IN ('CHECKIN', 'BALANCE', 'VALIDATE')),
    business_date TEXT NOT NULL,
    dedup_key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL CHECK (source IN ('SCHEDULE', 'MANUAL', 'RECOVERY')),
    -- Simulation was removed in v3: only real execution may be stored. Existing
    -- databases keep the older CHECK; fresh ones are stricter on purpose.
    mode TEXT NOT NULL CHECK (mode IN ('LIVE')),
    state TEXT NOT NULL CHECK (state IN (
        'QUEUED', 'RUNNING', 'RECONCILE', 'RETRY_WAIT', 'SUCCESS', 'ALREADY', 'INELIGIBLE',
        'INACTIVE', 'AUTH_REQUIRED', 'WAIT_WINDOW', 'NEEDS_HUMAN', 'DRIFT', 'FAILED',
        'EXPIRED', 'CANCELLED')),
    due_at INTEGER NOT NULL,
    deadline_at INTEGER NOT NULL,
    lease_until INTEGER,
    lease_owner TEXT,
    fence INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    contract_version TEXT NOT NULL,
    credential_version INTEGER,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    completed_at INTEGER,
    error_code TEXT,
    result_json TEXT
);
CREATE INDEX ix_jobs_pick ON jobs(state, due_at, deadline_at);
CREATE INDEX ix_jobs_account_day ON jobs(account_id, business_date);
CREATE INDEX ix_jobs_created ON jobs(created_at DESC);

CREATE TABLE claim_intents (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    step TEXT NOT NULL,
    remote_activity_id TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('PREPARED', 'SENT_UNKNOWN', 'CONFIRMED', 'REJECTED')),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE (job_id, step)
);

CREATE TABLE attempts (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    attempt_no INTEGER NOT NULL,
    phase TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    http_status INTEGER,
    safe_code TEXT,
    safe_message TEXT,
    UNIQUE (job_id, attempt_no, phase)
);

CREATE TABLE reward_events (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id),
    platform_id TEXT NOT NULL REFERENCES platforms(id),
    account_id TEXT NOT NULL REFERENCES accounts(id),
    amount TEXT NOT NULL,
    unit TEXT NOT NULL,
    remote_receipt_hash TEXT,
    business_date TEXT NOT NULL,
    observed_at INTEGER NOT NULL,
    UNIQUE (platform_id, account_id, remote_receipt_hash)
);
CREATE INDEX ix_rewards_day ON reward_events(platform_id, business_date);

CREATE TABLE balance_snapshots (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    unit TEXT NOT NULL,
    remaining TEXT,
    total TEXT,
    observed_at INTEGER NOT NULL,
    completeness TEXT NOT NULL CHECK (completeness IN ('EXACT', 'PARTIAL', 'UNKNOWN')),
    source TEXT NOT NULL,
    job_id TEXT REFERENCES jobs(id)
);
CREATE INDEX ix_balance_latest ON balance_snapshots(account_id, observed_at DESC);

CREATE TABLE balance_buckets (
    id INTEGER PRIMARY KEY,
    snapshot_id TEXT NOT NULL REFERENCES balance_snapshots(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    remote_bucket_key TEXT,
    remaining TEXT,
    total TEXT,
    expires_at INTEGER
);
CREATE INDEX ix_buckets_expiry ON balance_buckets(expires_at);

CREATE TABLE drift_events (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    job_id TEXT REFERENCES jobs(id),
    contract_version TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    safe_summary TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    resolved_at INTEGER
);

CREATE TABLE notification_outbox (
    id TEXT PRIMARY KEY,
    dedup_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('PENDING', 'SENDING', 'SENT', 'RETRY', 'FAILED')),
    due_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_until INTEGER,
    created_at INTEGER NOT NULL,
    sent_at INTEGER
);
CREATE INDEX ix_outbox_due ON notification_outbox(state, due_at);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    action TEXT NOT NULL,
    target_id TEXT,
    safe_detail TEXT NOT NULL,
    actor TEXT NOT NULL,
    ts INTEGER NOT NULL
);
CREATE INDEX ix_audit_ts ON audit_log(ts DESC);
