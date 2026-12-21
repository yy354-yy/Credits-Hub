# M21 后端2：首页总览/汇总接口的计算口径审计与修复

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/app/api/summary.py`、`backend/app/services/balances.py`（仅 summary 相关函数）、`backend/app/api/jobs.py`（仅列表/分页读取部分）、`backend/app/db/repositories.py`（仅新增只读聚合查询）、`tests/**`、`backend/REPORT-M21-Summary.md`。
**不要动**：`adapters/**`、`services/scheduler.py`、`services/executor.py`、`api/auth.py`、`api/accounts.py`、迁移文件（额度后端 正在改这些）。
不写 `data/hub.db`、不重启 8080、不改前端/qa/docs/根文档。

## 任务：把「首页总览」背后的计算逻辑查清楚并修对

业主原话：「首页总览的计算逻辑还有显示 bug 之类的都审计一遍」。前端会按接口数字展示，所以口径错在你就等于页面错。

1. `GET /api/v1/summary`（`balances.summary`）逐字段审计：
   - 账号总数/启用数/归档数是否混入；
   - 「今日已签到 / 应签到」的分子分母（按账号时区、按调度是否存在、停用账号是否该算）；
   - 成功率/失败率分母（除零、只统计今日终态、NEEDS_HUMAN 是否算失败）；
   - 余额合计：是否含过期快照（超过 TTL）、是否含未接入平台、是否重复累加多币种；
   - 时区边界：`business_date` 用账号时区还是 UTC，跨日两分钟内会不会算错；
   - 缓存：返回值里的观察时间是否被前端误当「现在」。
2. `GET /api/v1/jobs` 列表/分页：`total` 与实际条数是否一致、排序稳定性、过滤条件是否漏 `state`。
3. 每发现一处「口径含糊」，在报告里写明你选了哪种口径、理由、对页面数字的影响，并加测试锁定。
4. 修复后用真实库的**只读副本**跑一遍，给出修改前后的实际数字对比（例如今日已签到从 3/8 变成 3/5 的原因）。

## 交付

- 代码 + 测试（`pytest -q` 全绿，当前 163）。
- `backend/REPORT-M21-Summary.md`：逐字段口径表、改动、前后数字、仍存疑处。
- 若发现前端也用同样错误口径二次计算（比如自己又过滤了一遍归档账号），在报告里点名，前端2 会去改。

## 回报

改了哪些文件、pytest 数字、口径表结论、需要总控裁决的业务定义（例如「应签到」到底算什么）。
