# M13-b 后端：WorkBuddy 真实余额接口已确认（业主提供 + 总控实测通），按此实现

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`。不改前端、qa、docs、根文档、CONTRACT；不要写 `data/hub.db`。

## 总控实测结果（2026-12-17 01:30，真实账号，只读 POST）

请求头（与既有 WorkBuddy 真实适配器一致）：`Accept: application/json`、`Authorization: Bearer <CLI JWT>`、`Content-Type: application/json`、`X-User-Id: <uid>`、`X-Domain: <domain>`、`User-Agent: WorkBuddy`；body 用 `{}`；超时 30s；host 白名单仍只 `copilot.tencent.com`。

| 用途 | 方法/路径 | 结果 |
|---|---|---|
| 余额汇总 | `POST https://copilot.tencent.com/billing/meter/get-user-resource-summary`（**注意：没有 `/v2` 前缀**） | 200，`data.TotalCredits="2200"`，`data.Packages[]`（200 / 500 / 1500，`CycleRemainCapacity`、`CycleTotalCapacity`、`CapacityUnit=credits`），`data.CreditGroups[]`（plan_base / plan_bonus / addon） |
| 资源明细 | `POST https://copilot.tencent.com/v2/billing/meter/get-user-resource` | 200，`data.Response.Data.TotalDosage=2200`，`data.Response.Data.Accounts[]` 每包一条：`PackageCode`、`CapacityRemain`、`CapacitySize`、`CycleCapacityRemain`、`CycleEndTime`（如 `2027-01-15 15:26:31`）、`ProductName`、`SubProductName` |
| 签到状态 | `POST https://copilot.tencent.com/v2/billing/meter/checkin-activity-status` | 已知：`total_credits` 是签到累计，**不是余额** |

带 `/v2` 的 summary 路径返回 `404 Route Not Found`，不要再试。

## 要实现的映射（冻结建议，写进 CONTRACT §11 由总控负责，你先按此实现）

- `balance.remaining = data.TotalCredits`（十进制字符串），`total = 同值`，`unit = workbuddy_credits`，`completeness = EXACT`，`observed_at = now`，`evidence = LIVE`。
- `buckets`：按 `PackageCode` 关联两个接口——label 用 `PackageName`/`PackageCode`，`remaining = CycleRemainCapacity`，`total = CycleTotalCapacity`，`expires_at` 取 resource 里该包的 `CycleEndTime`（按 `Asia/Shanghai` 解析为 UTC 时间戳）。关联不到 expiry 的包 `expires_at=null`，不猜。
- 失败映射沿用 §11：401 → `AUTH_REQUIRED`；403 → `NEEDS_HUMAN`；429 → `RETRY_WAIT`（带 retry_after）；5xx → 有限重试；响应缺 `TotalCredits` → `DRIFT`（不要回填 0）。
- 金额一律字符串、不跨单位相加；`total_credits`（签到累计）继续不写余额。

## 同时必须完成的堵漏（优先级最高，业主已再次遇到）

- 真实凭据（`CLI_AUTH`/`SESSION_JSON`）账号的 BALANCE 任务一律走真实路径，**禁止** mock adapter、**禁止** 写 `MOCK_FIXTURE` 快照；真实路径不可用 → `NEEDS_HUMAN` 且不写快照。
- 删除 `mock.fallback_fixture` 对未知账号生成假余额的行为（生产路径不得出现任何假数；mock 仅测试/显式 demo 使用）。
- 补测试：真实账号 SIMULATION 余额任务不产生假快照；两个真实接口的成功/401/403/429/缺字段分支（`httpx.MockTransport`，禁止测试真联网）；buckets 关联与 expiry 解析。

## 验证与回报

`cd backend && python -m pytest -q` 全绿（基线 98+）。回报：改动文件、测试结果、真实接口一次的脱敏字段摘要（不要输出 token/uid 原文）、任何偏差。改完先回一句「堵漏+余额完成」，由总控重启 8080 验证。
