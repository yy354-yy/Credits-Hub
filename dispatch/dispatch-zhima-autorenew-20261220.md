# 派单：修复芝麻（zhima_cn）登录态不自动续期

日期：2026-12-20　派单人：额度总控　执行人：额度后端（deepseek-v4.1-flash）
写边界：只写 `backend/**` 与 `tests/**`；`data/hub.db` 只由运行中的服务写。不要重启 8080、不要改 CONTRACT/PROGRESS/README。

## 业主原话

> 芝麻的登录态不是官方自动续签吗，现在提示我登录态过期了，这个部分逻辑需要给我修复一下

## 现状与证据（我已核对）

- 账号 `acct-6bea2302a59e4cedb7daf5d99744b2c4`（label `133****0630`，`platform_id=zhima_cn`）。
- `credentials.expires_at=1797608533`，现在约 `1797680577`（已过期约 20 小时），`version=1`、`updated_at=1797522135` —— 自上次短信登录后**从未续期过**。
- `backend/app/api/zhima.py` 里手动续期接口的 docstring 自己写了：「手动续期芝麻会话（自动续期等 keepalive/网关重试接入后再补）」→ 说明**自动续期确实没接**。
- `backend/app/services/zhima_lane.py` 已有 `refresh(record)`（POST `/system/login/token/refresh`、`/exchange/token`，带 refreshToken），但目前**只有 `api/zhima.py` 的手动接口会调它**。
- `backend/app/services/gateway.py`（约 487–499 行）芝麻通道直接用 access token 调 `zhima_lane.stream/chat`，遇到 401/403 不会刷新重试。

## 要求

1. **定时续期**：沿用现有 scheduler / `session_scan` 的「到期前 24h 刷新」机制（参考 WorkBuddy、MiniMax 已实现的路径），对 `zhima_cn` 账号：`expires_at` 在 24h 内、或已过期但 `refresh_token` 存在时，调 `zhima_lane.refresh()`；成功则用 `credentials.save_cli_tokens` 落新版本（新 access/refresh/expires_at）并把 `auth_status` 置回 `VALID`；失败则置 `EXPIRED` 并写中文 `safe_reason`（提示需要重新用手机号登录），同时走现有通知/outbox（若已有）。
2. **网关 401/403 自动续期一次并重试**：芝麻通道请求收到 401/403 时，刷新一次凭据、落库，再重试原请求；重试仍 401 才报需要重新登录（`AUTH_REQUIRED` 语义），不要把偶发过期直接甩给用户。
3. 不新建调度器、不引入新依赖；复用现有 `zhima_lane.refresh` 与凭据存储。
4. **真实上游未测**（需要业主的 refresh token 才能验证）；单测用现有 mock/假 transport 覆盖：到期前刷新成功、已过期刷新成功、刷新失败置 EXPIRED、网关 401→刷新→重试成功、刷新后仍 401。
5. 跑 `cd backend && python -m pytest -q`，全绿后把改动文件清单、测试数、以及「哪些没验证」写在回复里。

## 交付方式

回信（`orca orchestration reply`）给我：改了什么、测试结果、风险/未测项。我负责重启 8080 并在真实账号上复测续期是否生效。
