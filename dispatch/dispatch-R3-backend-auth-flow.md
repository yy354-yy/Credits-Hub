# 返工 R3：授权后 VALIDATE 任务永久排队 + 过期任务不清理 + 去重返回死任务

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`。不改 `CONTRACT.md`、`frontend/`、`qa/`、`docs/`、根文档，不部署、不推送、不外发。

## 现象（业主本机实测，2026-12-16 21:10 前后）

1. UI 新建账号（契约要求默认 `enabled=false`）。
2. 在该停用账号上提交模拟授权：`POST /api/v1/accounts/{id}/authorization/token` → 202，`auth_status` 立即变 VALID，并生成 `VALIDATE` 任务。
3. 该 `VALIDATE` 任务**永远停在 QUEUED**，`attempts=0`。
   - 原因：`repositories.claim_next_job` 的 WHERE 条件含 `AND a.enabled=1 AND a.archived_at IS NULL`，停用账号的任务不被领取；120s 后 `deadline_at` 过期，更不可能被领取。
   - 过期后没有任何扫描把它转成 `EXPIRED`，任务永远挂在 QUEUED，`/summary.pending` 居高不下。
4. 再点「校验授权」`POST /api/v1/accounts/{id}/validate`：`_create_validate_job` 的 dedup_key（`account|business_date|VALIDATE|SIMULATION`）命中那条死任务，**返回同一个 job id**，即使此时账号已启用也永远执行不了，当天无法重试。

复现数据（可作验收证据）：
- account `acct-6dd6df720c3d4fcbad9dc76964883a4c`（已删除）、job `job-3d6629dc38f5496ca39622aa55fe2853`：
  `state=QUEUED due_at=1797427033 deadline_at=1797427153 attempts=0`，账号 enabled 改为 true 后仍是 QUEUED，再次 POST /validate 仍返回该 job id。
- 反例（正常顺序）：新建账号 → **先 PATCH enabled=true** → 再提交 token → VALIDATE 任务数秒内 SUCCESS，`auth_status=VALID`。

## 要求

1. **过期清理**：调度器的任务扫描（`HubScheduler.task_scan`）把 `state IN ('QUEUED','RETRY_WAIT')` 且 `deadline_at<=now` 的任务转为 `EXPIRED`，写 phase 与 result（`safe_reason` 如「超过执行截止时间」），并保证并发/租约安全、幂等、只扫本实例可处理的行。
2. **去重不返回死任务**：`POST /jobs/checkin`、`/jobs/balance`、`/accounts/{id}/validate` 的重复提交，dedup 命中已终结（`EXPIRED`/`CANCELLED`/`FAILED`/`SUCCESS` 等终态）的任务时不得返回该任务；`CHECKIN` 的「每账号每业务日一条成功/进行中」语义保持不变，只允许在可重试场景下新建。
3. **停用账号的只读校验**：`VALIDATE` 不产生写动作，不应被 `a.enabled=1` 挡住。建议 claim 条件改为 `(a.enabled=1 OR j.operation='VALIDATE')`；同时确认停用账号的 `CHECKIN`/`BALANCE` 仍不被执行（保持现有 gate 行为：`CANCELLED`）。
4. **测试**：补单元/契约/集成用例——停用账号授权后的 VALIDATE 能执行或明确终结、过期任务被扫成 EXPIRED、重复 POST 不再返回过期任务、启用账号正常链路不回归。
5. 不修改冻结契约的端点/字段/枚举/状态码；如确需变更先回报，不要自行改 `CONTRACT.md`。

## 验证与回报

- `cd backend && python -m pytest -q`：全绿，回报真实输出与用例数（当前基线 67 passed）。
- 用临时库 + uvicorn（127.0.0.1、单 worker）实测上面三条复现路径，回报命令与结果。
- 只回报给额度总控；改动文件清单、风险、未测项写进 `backend/REPORT.md` 追加小节。
