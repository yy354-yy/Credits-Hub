# M13 后端：WorkBuddy 真实余额口径 + 禁止模拟余额落到真实账号

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`tools/**`、`backend/REPORT.md`。不改 `frontend/`、`qa/`、`docs/`、根文档、`CONTRACT.md`、`dispatch/`；**不要写 `data/hub.db`**（生产数据由总控维护，测试只用临时库）。

## 业主反馈（2026-12-17）

「WorkBuddy 查积分余额发现数值不对，我的号应该是 2200，但现在查出是 209。」

## 总控已定位的事实（不要重复排查）

- 运行中库的余额快照：`account_id=acct-ce7cb3c7e17549569949071f7b263416`（唯一有效真实账号，`format=CLI_AUTH`），`unit=workbuddy_credits`，`remaining='209'`，`source='MOCK_FIXTURE'`，job 为 `BALANCE` + `mode=SIMULATION`。
- `backend/app/adapters/workbuddy_real.py` 的 `balance()` 直接 `raise UnsupportedOperation("余额接口未开放：total_credits 是累计签到积分，不是余额")`。
- `executor._execute()` 对 `BALANCE` 只判断 `job["mode"]=="LIVE"`，其余一律走 `_execute_balance` → mock adapter 的 `balance()`；`mock.fallback_fixture()` 为未知账号生成确定性假数字 → 209 由此而来。
- 总控已删除库中全部 `MOCK_FIXTURE` 快照与 `acct-demo-*` 模拟账号，因此现在该账号余额显示「—」而不是 209。

## 要做的事

### 1. 堵住「模拟余额落到真实账号」

- `BALANCE` 任务：账号凭据为 `CLI_AUTH` / `SESSION_JSON`（真实凭据）时，无论请求 mode 如何，一律按真实路径处理，**禁止**调用 mock adapter，**禁止**写入 `MOCK_FIXTURE` 快照。
- 真实路径未实现时终态 `NEEDS_HUMAN`（`CONTRACT_NOT_VERIFIED`，中文 safe_reason），不写任何余额快照，保留历史快照不受影响。
- 补测试：真实凭据账号提交 SIMULATION 余额任务 → 断言不产生 `MOCK_FIXTURE` 快照、不出现 mock 数字；mock 账号路径保持原样。

### 2. 找 WorkBuddy 真实余额接口（只读探测）

- 用现有 `CLI_AUTH` 凭据做**只读**探测，只允许 `copilot.tencent.com` 白名单 host，30s 超时，不跟随重定向，`trust_env=False`；**禁止**任何写操作（不得调用 daily-checkin）。
- 已知可用：`POST /v2/billing/meter/checkin-activity-status`（返回 `total_credits` 等，累计签到积分）。它**不是**余额，不得当余额写库。
- 目标：找到能表达业主所说 2200 的口径（可能是 credits 余额、套餐余量或账单接口），逐个记录真实响应字段；找不到就如实说明，不猜、不硬编码 2200。
- 若存在可用余额接口：新增 adapter `balance()` 真实实现（单位 `workbuddy_credits`，`remaining` 用真实字段，`observed_at` 用服务端时间），状态映射沿用 CONTRACT §11，`evidence="LIVE"`，仍受「账号+平台双开关」约束（见 §11.4）；写测试用 `httpx.MockTransport` + 本次脱敏真实响应，禁止测试真联网。
- 若不存在：给出一句话结论（例如余额只有客户端可见/无公开接口），并把它作为 `NEEDS_HUMAN` 的 safe_reason 文案依据。

### 3. 顺带回答（写进回报，不用改代码）

真实账号目前能否查询到正确余额，取决于第 2 步结论；若平台确无余额接口，前端只能显示「—/不可查询」，这与业主期望 2200 的差距要如实说明。

## 验证与回报

- `cd backend && python -m pytest -q` 全绿（当前基线 98 passed，只许多不许少）。
- 真实探测记录：请求方法/路径/状态码/脱敏后的关键字段（不得输出 token、uid 原文）。
- 回报给额度总控：结论、改动文件、测试结果、真实余额能否拿到、拿不到的准确原因、遗留风险。**不要**写库、不要重启 8080 实例、不要动前端。
