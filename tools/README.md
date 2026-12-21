# tools/ — 本地授权与排障（M10 / M10-B）

WorkBuddy 有两种接入方式，**首选 CLI 登录态**（真实、稳定、无需浏览器抓取）；
浏览器模式保留给 CLI 不可用或需要网页会话的情形。

## 一、CLI 模式（WorkBuddy 首选）

官方 CodeBuddy CLI（`@tencent-ai/codebuddy-code`）登录后会写出 auth 文件：

- Windows：`%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\Tencent-Cloud.coding-copilot.info`
- Linux：`$XDG_DATA_HOME/CodeBuddyExtension/Data/Public/auth/Tencent-Cloud.coding-copilot.info`
- 可用 `HUB_CLI_AUTH_PATH` 覆盖。

Hub 端点：

```powershell
# 1) 只读排障：打印路径/是否存在/token 长度/脱敏 uid/domain（绝不打印 token）
python tools/cli_auth_check.py

# 2) 读 CLI 登录态并提交（需要管理员密码）
$env:HUB_ADMIN_PASSWORD = '<管理员密码>'
python tools/cli_auth_check.py --account-id acct-... --base http://127.0.0.1:8080
```

等价 API：`POST /api/v1/accounts/{account_id}/authorization/cli`（无 body，CSRF 必需）。
服务端读取文件、做一次只读探测、把 JWT 加密入库（`mode=CLI_AUTH`），并排队一个
VALIDATE 任务。token 不会出现在日志、响应或状态接口中，数据库里只有密文。

错误码：`CLI_AUTH_MISSING`(409)、`CLI_AUTH_INVALID`(409)、`CLI_AUTH_REJECTED`(409，探测 401)。

真实签到写操作受**双开关**约束：`account.live_enabled=true` 且平台
`platform_policy.live_allowed=true`（即 `platforms.live_enabled`）同时开启才允许；
默认两者都关闭，关闭时 `POST /jobs/checkin`（`mode=LIVE`）返回 409 `LIVE_NOT_APPROVED`。

## 二、浏览器模式（保留）

`auth_helper.py` 用 Playwright 驱动**已安装的 Edge** 完成真实网页登录，把
cookies + 白名单 `localStorage` 提交给 `/authorization/session`；加密在服务端完成，
助手不打印、不落盘任何令牌。

```powershell
cd backend
python -m pip install -r requirements-dev.txt   # 仅助手需要 Playwright

# 只检查浏览器/CDP 是否可用（不登录、不抓取）
python tools/auth_helper.py --dry-run

# 真实登录并提交会话
$env:HUB_ADMIN_PASSWORD = '<管理员密码>'
python tools/auth_helper.py --base http://127.0.0.1:8080 --account-id acct-... --timeout 300
```

`channel="msedge"` 使用系统已安装的 Edge，无需 `playwright install` 下载浏览器。
助手使用独立的 `user_data_dir`（默认系统临时目录 `hub-auth-helper/<account>`），
不会读取或写入日常浏览器配置；登录（扫码/短信）由用户本人在 Edge 窗口中完成。

浏览器会话目前只用于 WorkBuddy 的**只读探测**；真实签到请使用 CLI 模式。

## 三、真实余额只读探测（M13）

`workbuddy_balance_probe.py` 用 CLI 登录态调用 WorkBuddy 桌面端同款的余额接口，
只读、单 host、不写库、不调用签到写接口，也不打印 token/uid 原文：

```powershell
python tools/workbuddy_balance_probe.py
python tools/workbuddy_balance_probe.py --json
```

- 端点：`POST https://copilot.tencent.com/billing/meter/get-user-resource-summary`
- 真实余额字段：`data.TotalCredits`（单位 `workbuddy_credits`）
- `checkin-activity-status` 的 `total_credits` 是累计签到积分，**不是**余额

