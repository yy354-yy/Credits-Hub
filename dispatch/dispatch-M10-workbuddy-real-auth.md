# M10 真实授权 PoC（WorkBuddy CN）：浏览器登录 → 加密会话 → 只读探测

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、新增 `tools/**`。不改 `CONTRACT.md`、`frontend/`、`qa/`、`docs/`、根文档，不部署、不推送。

## 背景（业主明确决定，边界已变更）

业主决定接入真实平台授权：程序拉起浏览器，用户在里面完成真实登录（扫码/短信），后台记住登录态，过期后重新登录。**优先 WorkBuddy**。
因此本项目从「仅模拟」进入「真实授权 PoC」阶段。风险已知并记录：平台无官方集成许可，用登录态调用其接口可能违反条款；凭据只加密存本机。禁止：指纹伪装、验证码绕过、设备伪造、账号池。

## 平台事实（来自 docs/01、docs/02，不得臆造）

- WorkBuddy CN：host `copilot.tencent.com`（E05 默认），**仅此 host 在白名单**。
- 只读接口：`POST /v2/billing/meter/checkin-activity-status`；写接口：`POST /v2/billing/meter/daily-checkin`。
- 认证：Bearer（来自官方客户端登录产物）；`401`=认证被拒、`403`=权限/活动限制、`10001` 不得当作已签（E14）。
- 网页登录后拿到的登录态能否调用上述接口**未验证**，这正是本阶段要探的。
- 不实现客户端密封凭据解密、不复制设备绑定凭据、不做 token 续期猜测。

## 交付内容

1. **凭据类型 `SESSION_JSON`**（新，向后兼容）
   - 内容：`cookies[]` + `localStorage` 中白名单键（`token`、`access_token`、`authorization`、`user` 相关的键名由实际抓取决定，其余一律丢弃）。
   - 沿用现有 `CredentialCipher`：绑定 `account_id/platform_id/format/version`，加密入库；任何日志、错误、响应里不出现明文。

2. **新增端点**（先实现，`CONTRACT.md` v2 由总控随后更新，字段按此为准）
   - `POST /api/v1/accounts/{account_id}/authorization/session`，body `{ "session": {...}, "source": "BROWSER_HELPER", "expires_hint": "<ISO8601|null>" }` → `202 { "validate_job_id": "..." }`；CSRF 必须校验；`manual_only` 平台 409。
   - `GET /api/v1/accounts/{account_id}/authorization/status` → `{ account_id, auth_status, format, captured_at, expires_hint, last_probe_at, last_probe_result }`（只读会话即可访问）。
   - 复用现有撤销端点：撤销时删除凭据并把 `auth_status` 置 `UNCONFIGURED`。

3. **WorkBuddy 只读适配器** `backend/app/adapters/workbuddy_real.py`
   - 只实现 `validate` 与「签到状态」只读探测：`POST https://copilot.tencent.com/v2/billing/meter/checkin-activity-status`。
   - 认证头取自 `SESSION_JSON`：若有 Bearer 型 token 用 `Authorization: Bearer ...`，否则用 cookie 头；两种都支持，运行时按抓到的内容选择。
   - 超时 10s；`401`→`AUTH_REQUIRED`；`403`→`NEEDS_HUMAN`（附 safe_reason）；`429`→`RETRY_WAIT`（尊重 `Retry-After`，上限内）；响应缺字段→`DRIFT`，不得当成功。
   - **写操作（daily-checkin）本阶段一律不实现**：保持 `409 LIVE_NOT_APPROVED`，等只读探测通过后由总控批准再开。
   - 主机白名单：除 `copilot.tencent.com` 外任何 URL 一律拒绝；`LIVE` 仍受账号 `live_enabled=false` 约束，默认全部禁用。

4. **本地授权助手** `tools/auth_helper.py`
   - 用 Playwright 驱动**本机已安装的 Edge**（`channel="msedge"`，独立 `user_data_dir`，不读取用户日常浏览器配置）。
   - 打开 `https://copilot.tencent.com`，等待用户完成登录（检测登录后的 URL/接口特征），抓 `cookies` + 白名单 `localStorage` 键。
   - 通过 `http://127.0.0.1:8080` 调用上面的 session 端点提交（加密在服务端做）；**不打印、不落盘任何明文令牌**。
   - `--dry-run`：只启动浏览器并输出 CDP 就绪，不导航登录、不抓取。
   - 参数：`--base`、`--account-id`、`--username/--password`（Hub 管理员登录用，或读环境变量 `HUB_ADMIN_PASSWORD`）、`--timeout`。

5. **测试**（全部用 httpx `MockTransport`，禁止真实网络）
   - session 加解密与绑定（错 account 解不开）、端点 CSRF/鉴权、`manual_only` 409、撤销后状态。
   - 适配器：200 正常、401、403、429、字段缺失 DRIFT、非白名单主机拒绝。

6. **依赖**：Playwright 若无则加入 `requirements-dev.txt`（仅助手用），并在 `REPORT.md` 写安装命令；若本机 pip 被沙箱拒绝，回报而不是绕过。

## 验证与回报

- `cd backend && python -m pytest -q` 全绿（基线 73 passed），回报真实输出。
- `python tools/auth_helper.py --dry-run` 能拉起 Edge（不登录），回报输出。
- 回报：改动文件清单、端点形状、令牌如何不进日志的证据、未测项（真实登录与真实接口调用由总控带业主执行）。
- 只回报给额度总控。
