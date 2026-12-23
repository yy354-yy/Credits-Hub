-- 011: remember who started a login session so background polling and
-- scheduler completion can write accounts.owner_user_id at creation time.
-- Existing rows keep NULL (legacy sessions are still claimed on poll).

ALTER TABLE auth_sessions ADD COLUMN owner_user_id INTEGER REFERENCES users(id);

CREATE INDEX IF NOT EXISTS ix_auth_sessions_owner
    ON auth_sessions(owner_user_id);
