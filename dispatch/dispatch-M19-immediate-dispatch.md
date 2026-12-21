# M19 后端：任务入队即执行（去掉最长 30s 的空等）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`、`backend/openapi.json`。不改前端/qa/docs/根文档/CONTRACT；不写 `data/hub.db`、不重启 8080。

## 业主反馈（实测数据）

点击「查余额」→ 完成 **11.5s**，其中 **10.4s 在 QUEUED**，真正 HTTP 只占约 1.1s。原因：`task_scan` 固定 30s 一轮，手动任务只能等下一次扫描。

## 要改

1. **入队即触发执行**：`POST /jobs/checkin`、`POST /jobs/balance`、`POST /accounts/{id}/validate`、调度器到期任务创建后，立即唤醒执行器（asyncio `Event`/`Condition` 或等价机制），不必等 30s 扫描。
2. 保留 30s `task_scan` 作为**兜底**（崩溃恢复、漏唤醒），不得删除。
3. 不得破坏既有并发语义：同账号互斥（租约 + `NOT EXISTS` 同账号 RUNNING）、fence、`claim_intents`、单实例锁；唤醒后仍走同一 `claim_next_job` 路径。
4. 目标延迟：手动任务从 202 到 RUNNING < 1s（本机实测），HTTP 真实耗时叠加在外。
5. 前端轮询不必改；如 `poll_after_ms` 相关建议值有变化，报告即可。

## 测试

- 新增用例：创建 job 后无需等待扫描即被执行（用假时钟/事件断言 RUNNING 在 <1s 内出现，不 sleep 30s）。
- 兜底仍有效：不唤醒时 30s 扫描能捞起任务。
- 同账号互斥、并发隔离仍成立。
- `cd backend && python -m pytest -q` 全绿（当前 171）。

## 回报

改动点、pytest 数字、以及在本机重启前的**单元级**延迟证据。真实重启与端到端计时由总控做。
