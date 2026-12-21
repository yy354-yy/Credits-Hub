# M10-B 真实签到接入：WorkBuddy CN（CodeBuddy CLI 登录态）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`tools/**`。不改 `frontend/`、`qa/`、`docs/`、根文档；`CONTRACT.md` 已由总控更新（见 §11，接口按其为准）。

## 已由总控实测的事实（2026-12-16，真实账号）

- 官方 CLI `@tencent-ai/codebuddy-code@2.191.3` 登录后，凭据文件：
  - Windows `%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\Tencent-Cloud.coding-copilot.info`
  - Linux `$XDG_DATA_HOME/CodeBuddyExtension/Data/Public/auth/Tencent-Cloud.coding-copilot.info`
  - JSON 顶层 `account`/`auth`/`accounts`；`auth.accessToken` 是**明文 JWT**（无需解密），`auth.tokenType=Bearer`，`auth.domain`、`account.uid`、`account.nickname` 可用。
- 请求头：`Accept: application/json`、`Authorization: Bearer <token>`、`Content-Type: application/json`、`X-User-Id: <uid>`、`X-Domain: <domain>`、`User-Agent: WorkBuddy`。
- `POST https://copilot.tencent.com/v2/billing/meter/checkin-activity-status`（**无 body**）实测 200：
  `{"code":0,"msg":"OK","data":{"active":true,"today_checked_in":true,"daily_credit":100,"today_credit":100,"total_credits":200,"cumulative_days":2,"streak_days":2,"activity_name":"Buddy应用",...}}`
- `POST https://copilot.tencent.com/v2/billing/meter/daily-checkin`（**无 body**）今日已签实测：`400 {"code":10001,"msg":"今天已签到，请明天再来"}`（幂等）。

## 要在 Hub 里实现的

1. **CLI 凭据读取**
   - 新配置 `HUB_CLI_AUTH_PATH`（可空）；为空时按上面的 OS 默认路径解析。
   - 读取后只保留 `accessToken`、`uid`、`nickname`、`domain`、`expiresAt`，其余丢弃；token 绝不写日志、不进响应、不进备份明文。
   - `POST /api/v1/accounts/{account_id}/authorization/cli`：读文件 → 校验 JWT 形状 → 调一次只读 status 探测 → 202 `{validate_job_id}`。
     错误：文件缺失 `CLI_AUTH_MISSING`(409)、结构不合法 `CLI_AUTH_INVALID`(409)、探测 401 `CLI_AUTH_REJECTED`(409)、平台 manual_only `CONTRACT_NOT_VERIFIED`(409)。
   - 凭据元数据写库：`mode=CLI_AUTH`、`external_account.masked_uid`（仅末 4 位可见）、`nickname`、`expires_at`；`GET /authorization/status` 回这些字段（见 CONTRACT §11.2）。

2. **WorkBuddy 真实适配器**（`backend/app/adapters/workbuddy_real.py` 改造为真实实现）
   - 依据 CONTRACT §11.4 的状态映射实现 `status` 与 `claim`：`active=false→INACTIVE`；`today_checked_in=true→ALREADY`；未签且 live 开启 → `POST /daily-checkin` → 成功 `SUCCESS(reward=<credit>, balance=null)`；`400+10001→ALREADY`；`429+10001` 先回查（已签 ALREADY，未签 RETRY_WAIT）；`401→AUTH_REQUIRED`；`403→NEEDS_HUMAN`；`5xx` 有限重试。
   - 双开关：`account.live_enabled=true` **且** `settings.platform_policy[platform].live_allowed=true` 才允许写；否则 409 `LIVE_NOT_APPROVED`。默认两者都保持关闭，只在业主批准时打开。
   - 白名单 host 仅 `copilot.tencent.com`；10s 超时；不跟随重定向；`trust_env=False`。
   - `total_credits` 只能作为「累计签到积分」展示或存快照注解，**不得**写入余额。

3. **网络与测试**
   - 单测/契约测试全部用 `httpx.MockTransport`，fixture 用上面脱敏后的真实响应，禁止测试真实网络。
   - 覆盖：200 未签、200 已签、400+10001、429+10001（回查已签/未签两分支）、401、403、5xx、token 不出现在日志/响应/DB 明文中、凭据文件缺失、JWT 非法、manual_only。

4. **助手脚本**（`tools/`）
   - `tools/cli_auth_check.py`：只读打印凭据文件路径、是否存在、token 长度（不打印值）、uid 脱敏、domain、以及调用 `authorization/cli` 的结果；供业主排障。
   - `tools/auth_helper.py` 的浏览器模式保留，但 WorkBuddy 首选 CLI 模式；README 说明两种模式。

5. **文档**：`backend/REPORT.md` 追加实测记录；`tools/README.md` 更新。

## 验证与回报

- `cd backend && python -m pytest -q` 全绿（基线 98 passed），回报真实数字。
- 用临时库起 uvicorn，对一个 `workbuddy_cn` 账号执行：`POST /authorization/cli` → 状态 200/202 → `GET /authorization/status` 看到 `mode=CLI_AUTH` 与脱敏外部账号 → 触发一次 VALIDATE 任务，用真实 CLI 登录态跑通只读探测（**允许一次真实只读请求**，写操作不要触发）。
- 回报：改动文件、端点实测输出（脱敏）、未测项。只回报给额度总控。
