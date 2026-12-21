# EVIDENCE-M21 — 多供应商接入与首页修复的验收证据

生成：2026-12-17 夜（总控）。每次验收只写「我实际跑过的结果」，未跑的通通标未测。

## 0. 早上先看这三条

1. **现在能用的**：8080 在跑（schema 4，`frontend/dist` 已是最新产物）。用两个 WorkBuddy 账号可真实查余额与签到：06:02 手动跑了一次，任务 1 秒完成，`platform_totals.workbuddy_cn.remaining=4400`。
2. **本轮最该看的两个数字**：接口 44 + 浏览器 108 项独立回归 **152 PASS / 0 FAIL / 0 未测**（`qa/m21/REPORT-M21f.md` §9–§10）；审计复核对重启开关、平台表、页面三处一致 **全部 PASS，新增 FAIL = 0**（`qa/AUDIT-M21-Reverify.md` §8–§9）。
3. **需要你拍板的一件事**：Qoder / TRAE 的真实登录与签到还没有真实凭据，只能证明接口与错误分类正确。给一个 Qoder PAT 就能在早上补最后一环；不给的话这三个平台按「接口完成、真实外呼未测」验收。问题在跟踪项里（供应商接入那条）。

过程中修掉一个阻断缺陷，值得知道：之前每次重启都会把 Qoder / TRAE / MiniMax 复位成「尚未接入」（界面按钮变灰），现在开关按 manifest 能力推导，05:26 重启后实测仍为 true。

**06:12 收尾一致性复跑**（同一份工作树、同一个 8080 实例）：`pytest` **222 passed**、`vitest` **149 passed / 15 files**、`smoke_m21.py` **23/23**、首页 CDP 检查 **25/25**（`frontend/verification/overview-check.json`）。

## 1. 及时执行（已实测，已关闭 item 36）

| 指标 | 改前 | 改后 |
| --- | --- | --- |
| POST /jobs/balance → RUNNING | 10.4s | 0.1s |
| 点击 → 终态 SUCCESS | 11.5s | 0.6s（2026-12-17 04:0x 复测，缓存外的一次真实查询） |

- 实测方式：本机 8080，真实账号 `acct-ce7cb3c7e17549569949071f7b263416`，脚本 `scripts/measure_job.py` 等价逻辑（轮询 `GET /jobs`）。
- 单测证据：`backend/tests/integration/test_immediate_dispatch.py`（4 项），202→RUNNING 0.0323s；全量 `pytest -q` **167 passed**（2026-12-17 03:4x，由后端跑出，审计独立复跑同为 167 passed）。
- 实现：`scheduler.py` 的 `wake_executor()/kick()/_wake_loop()`；`api/jobs.py`（checkin/balance）、`api/accounts.py`（validate）、`schedule_scan` 入队即唤醒；30s `task_scan` 仅兜底。
- 未改：并发、租约、fence、同账号互斥、单实例锁。

## 2. 删模拟（已完成，独立核查）

- `backend/app/adapters/mock.py` 不存在。
- `backend/app` 内 `MOCK_FIXTURE|SIMULATION|seed-demo|mock_max_delay` 检索 0 条。
- `POST /jobs/balance` body `mode=SIMULATION` → **422**「模拟执行已移除，只支持真实执行」（`scripts/smoke_m21.py` 实测）。
- 库内 8 个平台行保留；未接入平台 `capabilities=[]`、`live_enabled=0`；临时库实例启动不崩（后端自测，2026-12-17）。

## 3. M21 冒烟（2026-12-17 04:50 重启后复测，`scripts/smoke_m21.py`）

```
23 passed, 0 failed        # 结构冒烟
30 passed, 0 failed        # 加 --probe-imports：三平台无效令牌 → FAILED + 人话原因，且不建账号
```

覆盖：health、登录/CSRF、平台数量、SIMULATION 拒绝、`/platforms` 的 `login_methods`/`capabilities`（workbuddy `QR`、qoder `PAT+IMPORT`、trae `IMPORT`、minimax 仅 `VALIDATE`）、四个导入失败分支、`/summary` 的 `accounts`/`checkin`/`counts` 字段与三条自洽等式、`generated_at`、`jobs.total`、坏日期 422、读接口无 token。

重启前基线（04:0x）为 `19 passed, 5 failed`，失败项全是 `login_methods` 为空——已修复并复测通过。

## 4. 首页数据实测（发现问题 → 已修复，04:50 复测）

修复前：`counts.executed=16` 与 `by_state={SUCCESS:16,CANCELLED:4}` 不一致；`incidents` 含已归档账号旧告警、`account_label` 乱码；合计 4400 是否含过期快照不明。

修复后实测（8080，真实库）：
- `accounts = {total:2, enabled:2, archived:16, all:18, live:2, scheduled:2, disabled:0}`
- `checkin = {expected:2, signed:2, need_login:0, checked:2, by_state:{SUCCESS:2}, success_rate:1.0}`
- `counts = {executed:20, success:20, total:20, by_state:{SUCCESS:20}}`；`total == sum(by_state)`，`executed == total - CANCELLED` 成立
- `generated_at = 2026-12-16T20:50:43Z`；`platform_totals.workbuddy_cn.remaining="4400"`（字符串带单位）
- `incidents` 不再含归档账号（冒烟项 `summary.incidents_no_archived` PASS）

## 5. 验收清单（2026-12-17 04:57 状态）

- [x] 三平台 `login_methods` 与 capabilities 落地，冒烟 30/30。
- [x] Qoder PAT 失败分支：无效令牌 → `state=FAILED` + `safe_reason="令牌无效或已过期，请在 Qoder 重新生成"`，不建账号。
- [ ] TRAE 设备码：**按政策不实现**（无设备码端点，改用 `IMPORT`）；改用导入失败分支验证 → 通过。
- [x] MiniMax 导入非法 JSON → `FAILED`；能力仅 `VALIDATE`；签到/余额一律 `NEEDS_HUMAN`（红线：不实现逆向签名）。
- [ ] 三平台真实签到与余额：**无真实凭据，标未测**；拿到凭据后补测。
- [x] 首页口径修复：字段与三条等式实测通过（`qa/AUDIT-M21-Overview.md` 的高 2 项已由后端2 修复，待审计复验签署）。
- [ ] 四尺寸截图与端到端回归（额度测试 M21f 进行中）。
- [x] 重启 8080 后整体冒烟：23/23 + 30/30。
- [x] 全量后端测试：**212 passed**（`cd backend && python -m pytest -q`，04:53）。
- [x] 全量前端测试：**151 passed / 15 files**（04:54，总控复跑）。
- [x] 页面实测（前端2，`frontend/verification/overview-check.json` 25/25 PASS，截图 1440/390）：已签 2/2、共 2 个账号（另有 16 个归档）、合计 4,400、更新于「刚刚」与「额度读取：19 分钟前」分开、待登录 0 不显示、异常为空、无 `??` 与 U+FFFD、无横向溢出、0 页面异常。
- [x] 页面实测（审计，`qa/evidence/m21/reverify/reverify-dom.json`）：1440/375 无溢出；供应商页 minimax「已接入/仅查询」、qoder/trae「已接入」、lobsterai 与 3 个人工平台「尚未接入」；详情页 WorkBuddy 2/2、余额 2100/2300。
- [ ] 审计正式复验报告 `qa/AUDIT-M21-Reverify.md`：进行中。
- [ ] 额度测试 M21f 矩阵报告 `qa/m21/REPORT-M21f.md`：进行中。

## 6. 总控直接修复的四条（2026-12-17 05:05–05:30，均带测试）

审计 F1、裁定 E 的排程侧、以及 M21f 发现的「重启即降级」由总控直接改（后端已空闲，避免再等一轮）：

1. **F1 应签到按能力判定**：`app/services/balances.py::_is_signable` 增加 `"CHECKIN_CLAIM" in capabilities(platform_id)`。MiniMax 只有 `VALIDATE`，其账号不再虚增 `checkin.expected`。新增 `tests/unit/test_signability.py`（5 条）。
2. **排程业务日用全局时区**：`app/services/scheduler.py::scan_schedules` 的 `job.business_date` 改为 `business_date(now, app.timezone)`；签到窗口仍按账号本地日计算（`local_date`），否则跨时区账号的窗口会平移 8 小时。`tests/integration/test_summary_contract.py::test_scheduler_uses_global_business_date` 去掉 xfail 并改为固定时刻（2026-12-17T20:00Z：洛杉矶仍是 12-17，上海已是 12-18），断言任务归属 12-18。
3. 口径对齐：`accounts.live` = 真实平台上的启用账号数（8），`accounts.scheduled` = 可签到子集（6）；`tests/contract/test_m21d_summary_audit.py` 断言随之更新。
4. **重启不再把新供应商降级为「尚未接入」**（M21f 问题 1，阻断级）：`app/db/migrate.py::_sync_platforms` 原来写死 `live_enabled = 1 if platform_id == "workbuddy_cn" else 0`，每次启动都把 Qoder/TRAE/MiniMax 复位为 0，界面于是显示「尚未接入」、「添加账号」被禁用。改为按 manifest 能力推导：`integrated = bool(capabilities) and not manual_only`，四个已接入平台为 1，人工与未接入平台为 0。`tests/contract/test_platforms_accounts.py`（MiniMax 期望 `live_enabled=True`，并逐一断言 qoder/trae/minimax 为真、人工/未接入为假）与 `tests/contract/test_balances_summary_settings.py`（`live_allowed` 集合为四平台）更新到新口径；`scripts/smoke_m21.py` 的能力检查改为无条件断言，平台被降级时**显式 FAIL** 而不是静默消失。

结果：`cd backend && python -m pytest -q` → **222 passed, 0 failed**（05:27）；重启后复跑见 §8。

## 7. 05:26 重启后复测（平台开关修复的验收）

- `/health/ready`：`{"status":"ready","schema_version":4,"live_enabled":true}`，心跳 2026-12-16T21:25:36Z；库备份 `data/backup-hub-20261217-052246.db`。
- `GET /api/v1/platforms`（登录后实测）：`workbuddy_cn / qoder_cn / trae_cn / minimax_cn` 全部 `live_enabled=true`、`evidence=LIVE`；`lobsterai` 为 `NOT_INTEGRATED` 且 `capabilities=[]`；`qwen_office / codearts_doer / doubao_work` 为 `MANUAL_ONLY`、`capabilities=["MANUAL_ONLY"]`、live=false。**重启后仍为 true，说明启动不再复位开关。**
- 库内直查：`schema_version=4`，今日任务 30 条全为 SUCCESS(26)/CANCELLED(4)，`dedup_key` 重复 0 条。
- `scripts/smoke_m21.py` → **23 passed, 0 failed**；`--probe-imports` → **30 passed, 0 failed**。
- `cd backend && python -m pytest -q` → **222 passed**（05:31，含 `001_init.sql` 只允许 `LIVE` 的清理）。

独立复核（同实例）：

| 复核方 | 范围 | 结果 | 证据 |
|---|---|---|---|
| 额度测试 | 接口 44 项 + 浏览器 108 项（375/768/1440 × 6 页 + 键盘 + 供应商 + 字段缺失态） | **152 PASS / 0 FAIL / 0 未测** | `qa/m21/REPORT-M21f.md` §9–§10，日志 `qa/m21/logs/*-m21f-r{2,3}.*` |
| 额度审计 | 重启不再降级、`/platforms` 8 行、页面三处一致、迁移清理 | **全部 PASS，新增 FAIL = 0** | `qa/AUDIT-M21-Reverify.md` §9 |

M21f 报告的另两个 FAIL 属口径错位而非缺陷：`MANUAL_ONLY` 是产品定义的独立类别（已写入 `CONTRACT.md` §8 与 `dispatch/M21-provider-contract.md` §1），`001_init.sql` 的 `SIMULATION` CHECK 已删（旧库保留旧约束，新库更严格）。

收尾的前端改动（05:40 重建 dist，线上 `index-CYyR3HEO.js`）：
- 目录卡片把「仅人工记账」（千问 / CodeArts / 豆包）与「尚未接入」（LobsterAI）分开，依据 `manual_only` 或 `capabilities` 含 `MANUAL_ONLY`，不写死平台 id；详情页保留「尚未接入 + 添加账号禁用」。
- 删掉 `summary.checkin` / `summary.accounts` 的本地兼容回退：字段缺失时显示「—」而不是本地估算，避免两套口径并存（本轮实测注入缺失字段后首页显示「—」，无 `0 / 0`）。
- 前端用例 151 → **149**（随回退代码删掉 2 条），`npx vitest run` 149 passed / 15 files；`npm run build` 通过。

### 7.1 全链路真实外呼复测（06:02，WorkBuddy 业主自有账号）

在 05:26 之后的新代码上手动跑一次真实查余额（不是桩）：登录 → `POST /api/v1/jobs/balance`（`mode=LIVE`，账号 `acct-24f7097be0f24a428f386ef18ec85746`）→ 任务 **SUCCESS**，`created_at` 22:02:07Z → `completed_at` 22:02:08Z（**1 秒**），`attempts=1`；随后 `/summary.platform_totals.workbuddy_cn` 变为 `remaining=4400`、`observed_at=2026-12-16T22:02:08Z`、`completeness=EXACT`、`accounts=2`、`stale_accounts=1`（另一个账号的快照较旧，如实标注）。说明入队即执行、真实外呼、快照回写、汇总口径四条链路在最终代码上都通。

顺带核实账号标签：两个在用账号在库里已是 `YY-微信账号` 与 `19310270029`，页面显示正常；历史乱码只残留在已归档行（前端兜底显示「未知账号（已删除或归档）」），对应跟踪项已按「无需修复」关闭。

### 7.2 M21g：MiniMax Code 设备码登录（11:0x）

按业主晨间指令实现并部署（实例 11:04 重启，备份 `data/backup-hub-20261217-110117.db`）：

- `POST /api/v1/auth/sessions`，`{"platform_id":"minimax_cn","method":"DEVICE_CODE"}` → **201**，真实返回
  `{"state":"PENDING","auth_url":"https://account.minimax.cn/oauth-authorize?user_code=XXXX-XXXX","user_code":"XXXX-XXXX","expires_at":"...","poll_after_ms":3000}`。
  这是真实外呼：账号域可达、`mcode-public` 的 S256 PKCE 设备码被接受；一次有效约 5 分钟。
- `/platforms` 复核：`minimax_cn` `live_enabled=true`、`login_methods=["DEVICE_CODE","IMPORT"]`、`capabilities=["CHECKIN_STATUS","VALIDATE"]`、`disabled_reason="已接入真实接口"`。
- 代码：`pytest` **244 passed**（新增 22 条，全部 `httpx.MockTransport`，无真实网络）；前端设备码面板 151 用例 + build 通过。
- **仍未测**（必须等业主在授权页确认后才有数据）：授权完成后的 token 交换、账号绑定、签到状态查询、积分读取、refresh 轮换。本文件不写「已签到」之类的结论。

### 7.3 18:2x 迁移到 D 盘 + MiniMax 真实签到状态实测

- 项目已整体迁到 `D:\AI-Credits-Hub`（C 盘源目录已删），服务由计划任务 `AICreditsHub` 托管；迁移后 `/health/ready` ready、首页 200、`pytest 244 passed`。
- MiniMax 真实链路（业主设备码授权后的真实账号）：

| 步骤 | 请求 | 结果 |
|---|---|---|
| 设备码授权建号 | `POST /auth/sessions {"method":"DEVICE_CODE"}` + 业主授权 | 账号 `acct-06a6c207bec04bb4abf73a6151447702`，label `13343140630`，uid `***2704`，凭据加密入库 |
| 授权校验 | `POST /accounts/{id}/validate` | `auth_status` REVIEW→**VALID**，`last_probe_result=SUCCESS` |
| 签到状态查询 | `POST /jobs/checkin {"mode":"LIVE"}` | **HTTP 200**（`agent.minimax.cn`），`outcome=ALREADY`，`safe_reason=今天已签到`，`evidence=LIVE` |

- 因此「设备码登录」与「签到状态查询」两项从**未测**转为**实测通过**；领取（`CHECKIN_CLAIM`）与积分（`BALANCE_READ`）仍未声明能力、仍未实测。
- 设备码新建账号初始为 `auth_status=REVIEW`，需手动校验一次才通过 live 闸门（记录为已知体验问题）。

### 7.4 18:5x 业主授权开启 MiniMax 领取 + 真实领取调用

| 步骤 | 请求 | 结果 |
|---|---|---|
| 能力开启 | 重启 8080（PID 26584）后 `GET /api/v1/platforms` | `minimax_cn` → `["CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"]`，`live_enabled=true` |
| 真实领取 | 用库内凭据直接 `POST /minimax-cloud/api/v1/signin/claim` | **HTTP 200**，`claim_result=2` → `ALREADY`（幂等，不重复发放） |
| 回归 | `cd backend && python -m pytest -q` | **245 passed**；`tests/.tmp` 残留 0 |

- 依据：业主在跟踪项答复「开，明天自动领」。此前 18:2x 的状态查询已显示今日已签、积分 400 到账，因此本次领取必然返回 `ALREADY`；领取的**成功路径**由明日 09:00 排程首个真实任务验证。
- `BALANCE_READ` 仍不声明，MiniMax 账号不进余额合计。

### 7.5 18:5x M21i 建号后自动校验（已交付，真实上游未测）

- 三个绑定点都触发，复用与手动「校验」同一套探测：设备码换到 token 后、IMPORT 成功后、PAT 成功后；`_auto_validate` 自身不抛异常。
- 边界：探测墙钟上限 15s；超时 → `probe.outcome=TIMEOUT` + 中文 `safe_reason`，账号留 `REVIEW`；异常 → `FAILED` 同样留 `REVIEW`；两种情况下登录响应照常 2xx、账号不回滚。
- 独立复跑：`cd backend && python -m pytest -q` → **251 passed**（基线 245，+6），`tests/.tmp` 残留 0；服务已重启（PID 40936）。
- **未测**：自动校验尚未用真实上游跑过（需要业主重新扫一次设备码才能验证）；超时后不重试，要人工点「校验」。

## 8. 已知边界



- 本机未安装 Trae / Qoder / MiniMax 客户端，也没有三者的账号凭据。MiniMax 现在可以纯服务端走设备码登录（不需要客户端），但「授权一次」仍要业主本人完成；Trae / Qoder 的真实登录与签到仍需各自凭据，**真实调用未测**。
- Docker、72h 续航、HTTPS 反代、真实通知外发仍未测（与 M0 一致）。
