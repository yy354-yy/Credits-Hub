-- 007_gateway_key_secret.sql -- 让用户能找回自己的 API Key（加密保存可复制）
-- 迁移事务由 runner 包裹，本文件不含 BEGIN/COMMIT。
--
-- 设计要点：
--   * key_hash 仍然是唯一的鉴权依据（sha256），从来没有变；
--   * key_secret 额外存一份加密的完整 Key（Fernet，绑定 key id），
--     只给「Key 的属主本人或管理员」通过 GET /api/v1/gateway/keys/{id}/secret 读出，
--     用于「忘了 Key 就点复制」这个场景；明文不进日志、不进列表响应；
--   * 迁移前的旧 Key 没有密文（NULL），前端提示重建即可，不做猜测性还原。

ALTER TABLE gateway_keys ADD COLUMN key_secret TEXT;
ALTER TABLE gateway_keys ADD COLUMN secret_updated_at INTEGER;
