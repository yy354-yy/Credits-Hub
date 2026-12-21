# M18 后端：彻底移除模拟执行（mock 路由/适配器/种子/常量），只留真实接口

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`、`backend/openapi.json`。不改前端、qa、docs、根文档、CONTRACT；不要写 `data/hub.db`、不要重启 8080。

业主明确指令（2026-12-17）：所有模拟代码不要了，全部接真实接口。这是**删除**任务，不是隐藏开关。

## 必须删除

1. `backend/app/adapters/mock.py` 整个 mock 适配器、`MOCK_FIXTURE` 常量与 evidence、`fallback_fixture`、mock 令牌（`store_mock_token` 与相关分支）、`mock_max_delay_ms` 配置。
2. `mode=SIMULATION` 语义：`JobMode` 只剩 `LIVE`；`POST /jobs/checkin`、`/jobs/balance` 传 `SIMULATION` → `422 VALIDATION_ERROR`，文案「模拟执行已移除，只支持真实执行」；不默认任何值（不传也按 LIVE？**按 422 处理**更安全：要求显式 `LIVE`，避免误写）。
3. `python -m app.cli seed-demo` 命令与 8 平台/10 模拟账号种子、演示快照逻辑；`init-admin`/`gen-key`/`migrate`/`set-password`/`export-openapi` 保留。
4. 执行器中所有「真实凭据才走真实、其余走 mock」的分支：现在唯一路径就是真实适配器；账号无有效凭据 → `NEEDS_HUMAN`（文案「该账号未授权，请先登录」），平台无真实适配器 → `NEEDS_HUMAN`（文案「该平台尚未接入真实接口」）。
5. 前端可依赖的模拟相关字段/枚举（若响应里有 `mode=SIMULATION`、`evidence=MOCK_FIXTURE`）一并清除。

## 必须保留 / 兼容

- 平台注册表结构保留，但把只有 mock 的平台标记为未接入（capability 为空或 `live_enabled=0`），不得自动展示为可用。
- 测试：可以用 `httpx.MockTransport` 桩真实 HTTP、可以用测试内假适配器，但**不得**引用被删除的 mock 模块；依赖模拟语义的用例删除或改写为真实路径用例。
- 历史数据：库里已有的 MOCK_FIXTURE 快照不删除（总控负责清理），但所有读取路径不得再产生/展示为当前余额。

## 验证

`cd backend && python -m pytest -q` 全绿（当前 168）。回报：删除清单、残留 grep 结果（`grep -rn "MOCK_FIXTURE\|SIMULATION\|seed-demo\|mock_max_delay" backend/app` 应为空）、pytest 数字、`/jobs/balance` 传 SIMULATION 的 422 实测。不要动业主真实账号与凭据。
