-- 009: provider "forwardable" category flag and system announcements (items 16-19).
-- Run by the migration runner inside BEGIN IMMEDIATE/COMMIT; no transaction here.
--
-- * platforms.forwardable marks providers that can check in and be proxied by
--   the Hub API gateway. Older rows default to 0; migrate._sync_platforms()
--   realigns every row with the code manifest on each startup.
-- * announcements stores admin-authored notices. Only published rows whose
--   expires_at has not passed (and whose optional publish_at has arrived) are
--   shown by /announcements/active. publish_at is retained for compatibility
--   with the earlier scheduling request shape.

ALTER TABLE platforms ADD COLUMN forwardable INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS ix_platforms_forwardable ON platforms(forwardable);

CREATE TABLE announcements (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    level        TEXT NOT NULL DEFAULT 'info'
        CHECK (level IN ('info', 'warning', 'critical')),
    pinned       INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    status       TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'published', 'offline')),
    publish_at   INTEGER,
    published_at INTEGER,
    expires_at   INTEGER,
    created_at   INTEGER NOT NULL,
    updated_at   INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_announcements_active
    ON announcements(status, pinned DESC, published_at DESC, expires_at);
