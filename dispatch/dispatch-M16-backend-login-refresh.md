# M16 后端（取代此前 M15）：复刻官方登录流程 + refreshToken 自动续期（按业主指定参考实现）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`tools/**`、`backend/REPORT.md`。不改前端、qa、docs、根文档；`CONTRACT.md` 由总控写（§12 已由总控追加，以它为准）；不要写 `data/hub.db`、不要重启 8080。

## 背景

业主指定复刻 `https://github.com/Maquer/workbuddy-checkin`（MIT）的登录与续期。总控已从公开源码核对出以下事实（源码级，勿猜）：

**登录（浏览器授权 → 脚本轮询）**
- CN auth base：`https://copilot.tencent.com`；Global auth base：`https://www.workbuddy.ai`
- `POST {base}/v2/plugin/auth/state?platform=CLI`，body `{}` → `data.state`、`data.authUrl`（官方授权页链接，含 127.0.0.1 回调，浏览器提示无法访问是正常的）
- `GET {base}/v2/plugin/auth/token?state=<state>` 轮询 → `code==0` 时 `data.accessToken`（或 access_token）、`data.refreshToken`（或 refresh_token），以及 `expiresIn`/`domain` 等
- `GET {base}/v2/plugin/login/account?state=<state>`，`Authorization: Bearer <accessToken>` → 账号信息（uid、nickname、enterpriseId）
- 轮询请求 UA：`CLI/2.63.2 CodeBuddy/2.63.2`；超时 15s；轮询上限 15 分钟

**续期**
- CN：`https://copilot.tencent.com/v2/plugin/auth/token/refresh`；Global：`https://www.workbuddy.ai/v2/plugin/auth/token/refresh`
- **不需要 body**，需要 header：`X-Refresh-Token: <refreshToken>`、`X-Auth-Refresh-Source: workbuddy`、`Authorization: Bearer <accessToken>`（按源码）
- 响应里的新 `refreshToken` 必须回写（轮换）；到期前 24h 预刷
- 会话失效标记：错误信息含 `12153` 或 `Offline user session not found` → 标记 disabled/需重新登录，不再重试

**区域**：`codebuddy.cn`/`copilot.tencent.com` → CN；`workbuddy.ai` → Global。billing base 分别是 `https://www.codebuddy.cn`、`https://www.workbuddy.ai`（但我们已实测 `copilot.tencent.com` 也能出余额，保留现有 CN 路径不回退）。

## 要实现

1. **登录会话（服务端轮询，浏览器不碰 token）**
   - `POST /api/v1/auth/sessions` body `{"platform_id":"workbuddy_cn","region":"CN|GLOBAL"}` → 201 `{id, state:"PENDING", auth_url, expires_at, poll_after_ms: 1500}`；服务端立即调 auth/state，并在后台每 ~2s 轮询 token（最长 15 分钟）。
   - `GET /api/v1/auth/sessions/{id}` → `{id, state:"PENDING|AUTHORIZED|EXPIRED|FAILED|CANCELED", account:{id,label,masked_uid}|null, expires_at, safe_reason}`。AUTHORIZED 时已完成：拿 token → 拿账号信息 → 建/更新账号（label 用 nickname，uid 掩码存储与展示分离）→ 加密存 accessToken/refreshToken/expires_at/domain/region → 回写 `auth_status=ACTIVE`，并发一条审计（不含 token）。
   - `DELETE /api/v1/auth/sessions/{id}` → 204 取消（停轮询、丢弃临时状态）。
   - 同一时刻只允许一个 PENDING 会话；新会话作废旧会话。
2. **已有账号重新登录**：`POST /api/v1/accounts/{id}/login` → 同上会话，但 AUTHORIZED 时绑定到该账号（uid 必须一致，否则 FAILED + safe_reason）。
3. **自动续期**：keepalive（scheduler 每 30–60 分钟）对每个 CLIAUTH 账号：
   - `now >= expires_at - 24h` 才刷；用上面的 refresh 端点与 header；成功回写（含 refreshToken 轮换）并 `credentials.version+1`；
   - 401/403 或 12153/`Offline user session not found` → `auth_status=EXPIRED` + 一条「需重新登录」提醒（outbox 语义），不无效重试；网络/5xx → 指数退避，保持 ACTIVE。
   - 手动触发：`POST /api/v1/accounts/{id}/token/refresh` → 200 `{refreshed, expires_at}` 或 409 `AUTH_REQUIRED`；用于业主点「立即续期」。
4. **契约与安全**
   - 所有 token 只存加密字段，任何响应/日志/审计/错误信息里不得出现 token 原文；`auth_url` 可以给浏览器（官方域名）。
   - host 白名单仅：`copilot.tencent.com`、`www.codebuddy.cn`、`www.workbuddy.ai`；`trust_env=False`，不跟随重定向到白名单外。
   - 失败一律映射 CONTRACT §11 既有错误码；新增 `AUTH_SESSION_*` 语义见 CONTRACT §12。
5. **测试（全部 MockTransport，禁止联网）**：state→authUrl；轮询 PENDING→AUTHORIZED→落库；token 字段两种命名（camel/snake）；账号信息绑定；uid 不一致拒绝；取消会话；refresh 成功/轮换/401/12153/网络失败；token 不出现在响应与日志；过期判断；region 决定 base。

## 验证与回报

`cd backend && python -m pytest -q` 全绿。回报：改动文件、pytest 数字、是否用真实账号跑通过一次「登录会话」与一次「refresh」（真实调用要谨慎：refresh 会轮换，必须写回；登录会真实产生凭据，可用现有账号重登测试，若不确定只做 mock 验证并说明）。不要重启 8080、不动 data/hub.db。
