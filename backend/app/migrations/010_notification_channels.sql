-- 010: admin-managed external notification channels (item 20).
-- Run by the migration runner inside BEGIN IMMEDIATE/COMMIT; no transaction here.
--
-- notification_channels stores configured external channels. Sensitive fields
-- (webhook_url / smtp_password) are NOT stored in config_json; they live only
-- in secret_ciphertext encrypted with the app Fernet key bound to the channel
-- id. IF NOT EXISTS keeps this migration safe for databases that already ran
-- an earlier development build of 009.

CREATE TABLE IF NOT EXISTS notification_channels (
    id                TEXT PRIMARY KEY,
    channel           TEXT NOT NULL
        CHECK (channel IN ('feishu', 'wechat', 'email', 'webhook')),
    name              TEXT NOT NULL,
    enabled           INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    events_json       TEXT NOT NULL DEFAULT '[]',
    config_json       TEXT NOT NULL DEFAULT '{}',
    secret_ciphertext BLOB,
    created_at        INTEGER NOT NULL,
    updated_at        INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_notification_channels_enabled
    ON notification_channels(enabled);
