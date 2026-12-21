# M21 审计：首页总览口径 + 显示 bug + 新供应商真实性（只读）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
边界：只读。你可写 `qa/AUDIT-M21-Overview.md`、`qa/evidence/m21/**`（截图/日志）。不修改 backend/frontend/docs/根文档，不改数据库，不重启服务。只向额度总控回报，禁派单。

## 背景

业主睡前指令：「首页总览的计算逻辑还有显示 bug 之类的都审计一遍」；同时后端在接 TRAE CN / Qoder CN / MiniMax Code。你的活是**独立找错**，不是复述他们的报告。

## 审计点

### A. 首页总览（先做，趁后端2/前端2 还在改，先出问题清单）
1. 用后端 8080（admin/password123，只读）取真实数字：`/api/v1/summary`、`/api/v1/accounts`、`/api/v1/jobs`。
2. 逐项验算：总账号/启用/归档；今日已签到分子分母；成功率；余额合计；时区边界；过期快照是否被算进合计。
3. 前端 `OverviewView.vue`：是否二次过滤导致与接口不一致、空态/NaN/undefined、千分位、时间显示、窄屏、按钮重复提交、刷新时机。
4. 每发现一处，给出「复现步骤 + 期望 + 实际 + 证据（截图/响应片段）」。

### B. 新供应商真实性（实现到位后）
1. 全仓检索 `mock|SIMULATION|fixture|fake`，确认没有假数据路径。
2. 未接入平台点签到必须 422/NEEDS_HUMAN，不能返回编造结果。
3. 任何响应/日志/审计里不得出现 token 明文；凭据必须加密存库。
4. 新平台 capability 与实现是否一致（说 BAlANCE_READ 就必须真有余额接口，否则是虚假能力）。

### C. 回归
- 后端 `pytest -q`、前端 `npm run build`/`npx vitest run` 你自己各跑一遍，数字以你跑的为准。

## 交付

`qa/AUDIT-M21-Overview.md`：按严重度排序的问题表（阻断/高/中/低），每条带证据；末尾给「通过 / 需修复 / 未验证」三分类与未验证原因。证据截图放 `qa/evidence/m21/`。

## 回报

报告路径 + 一句话结论（几个阻断、几个高）+ 你认为总控必须马上处理的 3 条。
