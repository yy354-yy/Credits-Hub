# M15 后端：每账号 refreshToken 持久化 + 自动续期 + 12153 会话失效（排在 M13/M14 之后）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`tools/**`、`backend/REPORT.md`。不改前端、qa、docs、根文档、CONTRACT（§11 增补由总控负责）；不要写 `data/hub.db`。

## 背景（总控核对事实）

- 参考实现：`https://github.com/Maquer/workbuddy-checkin`（MIT）。其凭证结构 `auth{accessToken,refreshToken,expiresAt,domain} + account{uid,nickname}`，每账号一个文件；到期前 24h 刷新；`12153` 视为会话失效并标记需重新登录；Token 刷新端点 `POST /v2/plugin/auth/token/refresh`。
- 本机官方 CLI 登录态文件里**确实有** `auth.refreshToken`、`auth.refreshExpiresAt`、`auth.lastRefreshTime`、`auth.expiresIn/refreshExpiresIn`（总控只读核对字段名，未读值）。
- 我们的 `services/cli_auth.py` 只保留 `accessToken/uid/nickname/domain/expires_at`，`refreshToken` 被丢弃；`services/credentials.py` 也没有续期逻辑 → accessToken 过期后只能重新登录。凭据已按 `account_id` 分别加密存库，这点已满足多账号独立。

## 要做的事

1. **解析与存储**：`cli_auth` 增加 `refresh_token`、`refresh_expires_at`、`token_expires_in`（仅内部使用）；凭据明文结构增字段，仍用 Fernet 加密、仍按 account_id 存；**任何日志/响应/审计都不得出现 token 原文**。
2. **自动续期**：新增 keepalive 服务（复用 scheduler 心跳即可，例如每 30–60 分钟检查一次）：
   - 对 `CLI_AUTH` 账号，若 `now >= expires_at - 24h` 且 refreshToken 可用 → `POST https://copilot.tencent.com/v2/plugin/auth/token/refresh`（body 字段以真实响应为准，先用 `{"refreshToken": "<rt>"}` 或项目同款；host 白名单内、30s 超时、`trust_env=False`、不跟随重定向）；
   - 成功：回写新的 accessToken/refreshToken/expiresAt（refreshToken 轮换必须同步保存），更新 `credentials.version` 并写审计（不含 token）；
   - 失败：不删凭据；401/403 → 账号 `auth_status=EXPIRED` 并产生一次「需重新登录」提醒（outbox 已有语义）；网络错误 → 退避重试，不标失效。
   - **先做只读验证**：用一次真实 refresh 调用确认端点与字段（会轮换 token，必须把新值写回库，不可丢）；若风险不可控，先在 `tools/` 写一个手动探测脚本，由总控执行后再接线。
3. **12153 处理**：真实接口返回 `code=12153`（或等价会话失效）时，账号标 `EXPIRED`/需重新登录，任务终态 `AUTH_REQUIRED`，不得重试写操作。
4. **区域域名**：按 `auth.domain` 或凭据记录决定 base：`codebuddy.cn`/`copilot.tencent.com` → CN；`workbuddy.ai` → Global（README 口径）。未识别的 domain 保持现有白名单 host，不放开任意域名。
5. **测试**：解析含 refreshToken 的文件；续期窗口判断；刷新成功回写并递增 version；refreshToken 轮换；12153 映射；网络失败不误标；token 不出现在日志/响应/DB 明文的断言。全部 `httpx.MockTransport`，禁止测试真联网。

## 回报

改动文件、端点与字段的真实探测结论（脱敏）、测试结果、未测项与风险。不要重启 8080；真实 refresh 的成功结果要让总控知道，以便重启后验证自动续期生效。
