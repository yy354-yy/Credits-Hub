-- 005_multiuser_gateway.sql -- 多用户 + 内置网关(Key / 用量 / 账号归属)
-- 迁移事务由 runner 包裹, 本文件不含 BEGIN/COMMIT。
--
-- 设计要点:
--   * users 是新的登录主体; 老的单个 admins 行原样保留(CLI 仍在用), 并复制一份
--     进 users 作为 role='admin', 这样"原来那个管理员"升级后照样能登录。
--   * 普通用户会话单独放 user_sessions, 不复用 sessions(它硬绑 admins.id 外键)。
--   * accounts.owner_user_id: NULL = 共享(只有 admin 能建/看全部), 非空 = 属于某个用户。
--   * gateway_keys: 每个用户自己发的 API Key; key_hash 存 sha256, 明文只在创建时返回一次。
--   * gateway_usage: /v1/* 的调用流水, 按 user/key/channel 汇总。

CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    enabled       INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at    INTEGER NOT NULL,
    updated_at    INTEGER NOT NULL
);

INSERT INTO users (username, password_hash, role, enabled, created_at, updated_at)
SELECT username, password_hash, 'admin', 1, created_at, unixepoch() FROM admins;

CREATE TABLE user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_hash  TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX ix_user_sessions_exp ON user_sessions(expires_at);

ALTER TABLE accounts ADD COLUMN owner_user_id INTEGER REFERENCES users(id);
CREATE INDEX ix_accounts_owner ON accounts(owner_user_id);

CREATE TABLE gateway_keys (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    prefix       TEXT NOT NULL,
    key_hash     TEXT NOT NULL UNIQUE,
    channels     TEXT NOT NULL DEFAULT '',
    rpm_limit    INTEGER NOT NULL DEFAULT 0,
    daily_limit  INTEGER NOT NULL DEFAULT 0,
    enabled      INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at   INTEGER NOT NULL,
    last_used_at INTEGER
);
CREATE INDEX ix_gateway_keys_user ON gateway_keys(user_id);

CREATE TABLE gateway_usage (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    key_id      INTEGER REFERENCES gateway_keys(id) ON DELETE SET NULL,
    user_id     INTEGER,
    channel     TEXT NOT NULL,
    account_id  TEXT,
    model       TEXT NOT NULL DEFAULT '',
    endpoint    TEXT NOT NULL DEFAULT 'openai',
    status      INTEGER NOT NULL,
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    ms          INTEGER NOT NULL DEFAULT 0,
    stream      INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);
CREATE INDEX ix_gateway_usage_user ON gateway_usage(user_id, created_at DESC);
CREATE INDEX ix_gateway_usage_key ON gateway_usage(key_id, created_at DESC);
