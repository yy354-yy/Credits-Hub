# M14 后端：多账号并行签到（可配置并发）——接在 M13 之后做

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`。不改前端、qa、docs、根文档、CONTRACT；不要写 `data/hub.db`。

## 业主决定（2026-12-17）

「我要不限制登录账号，应该不会风控。」即：不限制可登录/可签到的账号数量，接受平台侧风控风险，要求多账号能并行签到，而不是排队一个个跑。

## 现状（总控已核对，不用重复排查）

- `scheduler.task_scan` 单线程，每 30s 扫一轮，`for _ in range(5)` 顺序调用 `executor.process_one`，一次只跑一个任务。
- `repo.claim_next_job` 已是 `BEGIN IMMEDIATE` + `UPDATE ... RETURNING` 原子租约，且带 `NOT EXISTS (SELECT 1 FROM jobs r WHERE r.account_id=j.account_id AND r.state='RUNNING')`，同账号天然互斥、不同账号可安全并发。
- 单实例锁、WAL、`busy_timeout=5000` 已具备；写入会串行化。
- 每个账号的 CLI 登录态是分别加密入库的（`credentials` 按 `account_id` 存 `CLI_AUTH`），同一时刻 CLI 文件只保留一次登录，但历史上登录过的账号凭据各自有效，因此多账号并行签到在凭据层可行。

## 要做的事

1. 新增配置 `HUB_EXECUTOR_CONCURRENCY`（默认 1，保持现状；业主环境建议 4–8），校验范围 1–32，非法值回落默认并记录一次警告。
2. 把 `task_scan` 的执行段改成有界线程池：最多 `concurrency` 个 `executor.process_one` 并发，单轮总任务上限可保留 5（或按并发数调整，说明理由）；`max_instances=1` 仍保留，避免同一扫描重叠。
3. 停机语义：`stopping` 置位后不再领取新任务，已在跑的任务按现有 lease 规则结束；`shutdown()` 等待线程收尾，超时有日志。
4. SQLite 写竞争：出现 `database is locked` 时按现有重试/退避处理，不得把任务误标失败；补一条并发压测（临时库，N=8 账号 8 任务并发，断言无重复执行、无跨账号互斥破坏、终态正确）。
5. 风控与限速（不绕过，只做自我保护）：同一平台并发任务加可配置最小间隔（默认 0——业主说不限速；但 429 必须按现有 `RETRY_WAIT`/`RETRY_EXHAUSTED` 处理，不得重发写操作）；把「平台限流/风控」写入回报的风险段，明确我们无法保证平台不风控。
6. 测试：并发下同一账号两任务只跑一个；不同账号任务可重叠执行（用桩适配器加 sleep 断言时间窗口）；暂停时只跑 RECONCILE；并发上限生效；配置非法回落。

## 回报

给额度总控：改动文件、配置名与默认值、并发压测真实输出、pytest 结果、风险与未测项。不要重启 8080、不要动前端数据。
