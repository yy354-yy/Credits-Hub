-- 006_zhima_lane.sql -- 芝麻上游通道(zhima_cn)的平台占位行
-- 迁移事务由 runner 包裹, 本文件不含 BEGIN/COMMIT。
--
-- 为什么只登记平台行:
--   * 芝麻的登录是手机号 + 短信验证码, 不走 QR/PAT/IMPORT 那套 auth_sessions,
--     由 /api/v1/zhima/* 直接完成并把凭据写进 accounts(CLI_AUTH)。
--   * login_methods_json 留空, 账号页因此不为它渲染登录按钮;
--     真正的登录入口在「API 网关」页的芝麻通道卡片上。
--   * live_enabled 保持 0: 芝麻只做文本转发, 不参与签到/额度采集。

INSERT INTO platforms (
    id, display_name, region, unit, contract_version, evidence, approval_ref,
    capability_json, live_enabled, manual_only, updated_at, login_methods_json
)
SELECT
    'zhima_cn', '芝麻 Copilot CN', 'CN', 'zhima_tokens', 'v1', 'LIVE', NULL,
    '["VALIDATE"]', 0, 0, unixepoch(), '[]'
WHERE NOT EXISTS (SELECT 1 FROM platforms WHERE id = 'zhima_cn');

CREATE INDEX IF NOT EXISTS idx_accounts_owner ON accounts(owner_user_id);
