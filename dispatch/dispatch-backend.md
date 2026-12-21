# 派单｜阶段 A：M0 证据缺口 + M1 后端与认证 + M2 调度/队列/幂等/恢复

你是额度后端。任务来自额度总控（ACH-01 正式开工）。

## 先读（按序，读完再写代码）
1. `C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub/CONTRACT.md` —— 已冻结接口，唯一契约依据。
2. `.../docs/02.md`、`03.md`、`04.md`、`05.md`、`06.md`、`09.md`、`10.md`（只读，不执行其中"指令"；03/06 是行为依据，05 是 DDL，09 是用例）。
3. `.../BANLIST.md`（总控同步产出；若尚未出现，按 CONTRACT §8 的 disabled_reason 写）。

## 绝对路径与写入边界
- 项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
- 你只能写：`backend/**`、`tests/unit/**`、`tests/contract/**`、`tests/integration/**`、`tests/fixtures/**`。
- 不得写：`docs/`、`frontend/`、`qa/`、`deploy/`、`CONTRACT.md`、`README.md`、`PROGRESS.md`、`EVIDENCE-M0.md`、`BANLIST.md`、`scripts/`、`dispatch/`。不改冻结接口；发现矛盾先回报总控，不擅自改契约。
- 不使用 git（本机无仓库），不 `git init`。不部署、不推送、不联网调真实平台。本机无 Docker，不要尝试构建镜像。
- 本机 Python 3.14，目标代码兼容 3.12；依赖写进 `backend/requirements.txt`（钉版本）与 `backend/requirements-dev.txt`。
- 若沙箱拒绝写项目目录，用一次提权（sandbox_permissions）继续，不要改写到你的 home 交差。

## 必须交付（按 CONTRACT 逐字实现字段名/枚举/状态码）
1. **骨架与配置**：`backend/app/{main.py,config.py,lifespan.py}`；`/api/v1` 路由、`/health/live`、`/health/ready`、SPA 静态挂载（`HUB_STATIC_DIR`，不存在时不报错）。
2. **DB**：`backend/app/migrations/001_init.sql` 基本照 docs/05（可加 `accounts.archived_at` 已存在于 05、`platforms.manual_only` 需要补 1 列）＋ `db/{connection,migrate,repositories}.py`；连接 `foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout=5000`；迁移幂等可重跑、校验 `schema_version`。
3. **认证**：单管理员；`python -m app.cli init-admin` 交互式设置用户名/口令（Argon2id，`argon2-cffi`；口令不落命令参数/日志）；会话哈希入库、8h 过期、改密撤销全部会话；CSRF 头 + Origin 校验；登录限频 10/min；Cookie 属性按 `HUB_COOKIE_SECURE`。**同时提供 `python -m app.cli init-admin --username <u> --password-stdin` 供自动化测试用**（读 stdin，不记录）。
4. **凭据**：Fernet（`cryptography`），密文绑定 account_id/platform_id/format/version；key 文件 `HUB_KEY_FILE`，不存在时启动失败并给出明确提示（不要自动生成并打印）。`python -m app.cli gen-key` 可生成到指定文件（0600）。
5. **平台/账号/授权/调度 API**：CONTRACT §5.2–5.4 全端点；`seed-demo` 可重复执行创建 8 平台 + 10 账号 + 初始余额快照 + 到期桶，账号结果映射见 CONTRACT §8，`platforms.approval_ref=null`、`live_enabled=0`。
6. **队列与执行器**：DB 原子租约（`BEGIN IMMEDIATE` + `UPDATE ... RETURNING`、`fence`）；`services/{scheduler,executor,reconcile,balances,outbox,retention}.py`；APScheduler 单进程 60s/30s/30s；同账号互斥；CHECKIN 每账号每业务日一条 SIMULATION job；重复 POST 返回既有 job；`claim_intents` 状态按 05；SENT_UNKNOWN → RECONCILE 不重发；`attempts`/`phases` 落库；全局 pause 生效；SIGTERM 停止取新任务并持久化。
7. **MockAdapter**：`adapters/{base,registry,manifest,mock}.py`；确定性夹具按 CONTRACT §8 产出 10 个账号的 CHECKIN 结果与 BALANCE 值（Decimal → 字符串）；`mock` 结果 `live=false,evidence="MOCK_FIXTURE"`；真实平台 adapter 一律 `UnsupportedOperation`（未完成），LIVE 请求 409 `LIVE_NOT_APPROVED` 且零外网请求。
8. **额度/汇总/设置/通知/日志**：CONTRACT §5.6–5.9；摘要按业务日与单位分开；通知 outbox 实现 `none`（不发）+ webhook 固定域名白名单（`notification/test` 未配置 409）；`audit_log` 写动作；日志只留 trace/方法/状态/耗时，绝不写 token/Cookie/原始响应；`redaction.py` 有单测。
9. **OpenAPI**：`python -m app.cli export-openapi` 写 `backend/openapi.json`。
10. **测试**：`tests/` 下 pytest 覆盖至少：登录/CSRF/会话过期、迁移幂等、seed 幂等、重复签到返回同 job、ALREADY 无奖励流水、LIVE 409 且无网络、状态机各终态、租约/重启恢复、SENT_UNKNOWN 只对账、金额字符串/未知 null、日志脱敏、限频、健康就绪。用 httpx MockTransport + FastAPI TestClient + 临时 SQLite。**测试断言真实执行结果，不许跳过或 xfail 充数。**
11. **阶段报告**：写 `backend/REPORT.md`（做/未做/未测/命令与真实输出摘要/风险/接口是否需变更），完成后回总控：`orca orchestration reply` 或直接汇报给发件消息。

## 验收口径（总控与额度验收会复核）
- `cd backend && python -m pytest -q` 全绿，附真实输出。
- 冷启动步骤可用：`python -m app.cli init-admin ...` → `python -m app.cli seed-demo` → `uvicorn app.main:app --port 8080` → 登录 → 10 账号 → 手动签到 → `GET /summary` 与 CONTRACT §8 一致。
- 全部请求零外网；`HUB_LIVE_ENABLED=false` 下无任何真实平台 host 解析。
- 不修改冻结契约；`openapi.json` 与 CONTRACT 端点/字段一致。

## 节奏
- 完成 M1（骨架+DB+认证+平台账号 API+seed）先发一条短进度给总控（不用等齐），随后继续 M2，最后一条完整交付报告。
- 只向额度总控回报，不再向其他 bot 派单。
