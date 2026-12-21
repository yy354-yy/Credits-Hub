-- 008: performance indexes for gateway pool, usage page, jobs and snapshots.
-- Idempotent: safe if an index already exists on a hand-patched database.
CREATE INDEX IF NOT EXISTS ix_gateway_usage_account_cover
    ON gateway_usage(account_id, created_at, tokens_in, tokens_out);
CREATE INDEX IF NOT EXISTS ix_gateway_usage_user_id_desc
    ON gateway_usage(user_id, id DESC);
CREATE INDEX IF NOT EXISTS ix_gateway_usage_created_at
    ON gateway_usage(created_at);
CREATE INDEX IF NOT EXISTS ix_jobs_state_created
    ON jobs(state, created_at DESC, account_id);
CREATE INDEX IF NOT EXISTS ix_jobs_account_created
    ON jobs(account_id, created_at DESC);
-- Matches list_jobs ORDER BY created_at DESC, id DESC so pagination stops
-- after LIMIT rows instead of sorting every matching job.
CREATE INDEX IF NOT EXISTS ix_jobs_created_id
    ON jobs(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS ix_jobs_account_running
    ON jobs(account_id) WHERE state='RUNNING';
CREATE INDEX IF NOT EXISTS ix_balance_buckets_snapshot
    ON balance_buckets(snapshot_id);
-- 005 created ix_accounts_owner; 006 added a duplicate idx_accounts_owner.
DROP INDEX IF EXISTS idx_accounts_owner;
ANALYZE;
