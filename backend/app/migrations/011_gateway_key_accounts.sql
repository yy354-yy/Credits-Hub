-- 011_gateway_key_accounts.sql -- 网关 Key 消费账号池
-- 迁移事务由 runner 包裹, 本文件不含 BEGIN/COMMIT。
--
-- gateway_keys.account_ids 存逗号分隔的账号 id 列表；空串表示不限制，
-- 沿用原有行为（该 Key 在已选 channels 内使用全部可用账号）。
ALTER TABLE gateway_keys ADD COLUMN account_ids TEXT NOT NULL DEFAULT '';
