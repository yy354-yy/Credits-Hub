-- M16: server-side QR/login sessions (CONTRACT §12.1)
CREATE TABLE auth_sessions (
    id TEXT PRIMARY KEY,
    platform_id TEXT NOT NULL,
    region TEXT NOT NULL,
    state TEXT NOT NULL,
    upstream_state TEXT,
    auth_url TEXT,
    expires_at INTEGER NOT NULL,
    poll_after_ms INTEGER NOT NULL DEFAULT 2000,
    account_id TEXT,
    bound_account_id TEXT,
    safe_reason TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX idx_auth_sessions_state ON auth_sessions(state);
CREATE INDEX idx_auth_sessions_created ON auth_sessions(created_at);
