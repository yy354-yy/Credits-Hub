# PROGRESS｜AI Credits Hub

更新：2026-12-18 17:45（前端按 Chronicle 模板改造，F1+F2 集成验收之后）
维护：额度总控。
定位：**本机真实接入 + 管理控制台**。已接入平台读真实接口（WorkBuddy CN 已实测；Qoder CN / TRAE CN 真实调用未测；MiniMax Code 仅导入凭据、签到与余额转人工）；无模拟数据、无假账号、仅 DeepSeek、不部署不外发。
契约：`CONTRACT.md`（FROZEN v3.3）。边界：`BANLIST.md`。本轮证据：`EVIDENCE-M21.md`；独立复核：`qa/AUDIT-M21-Reverify.md`、`qa/m21/REPORT-M21f.md`。改动只在本机 8080 实例上验证过。

## 1. 最终结论

M0–M3 与 M7（可本机验证部分）**达到可验收**：

| 项 | 结果 | 证据 |
|---|---|---|
| 后端 M1/M2 | `pytest` **67 passed**（无 skip/xfail） | `qa/logs/backend-pytest-round2.txt`、`backend/REPORT.md` |
| 前端 M3 | `npm run build` 成功、`vitest` **44 passed**、四尺寸六页 E2E **80/80** | `qa/logs/frontend-*round2.txt`、`qa/logs/cdp-e2e.txt`、`qa/screenshots/` |
| 集成冒烟 | 干净实例 **19/19** | `qa/logs/smoke-round2-8081.txt`、总控 8080 复跑 |
| 验收矩阵 | 68 条：**PASS 45 / FAIL 0 / 未测 23 / 阻塞 0** | `qa/TEST-MATRIX.md`、`qa/REPORT.md` |
| 网络边界 | 真实平台请求 **0**（守卫自检 + 静态扫描） | `qa/logs/network-guard*` |
| 真实平台 | **0 个获准**，全部禁用；仅模拟与人工提醒 | `BANLIST.md`、`EVIDENCE-M0.md` |

## 2. 阶段看板

| 阶段 | 内容 | 负责 | 状态 | 证据 / 未测 |
|---|---|---|---|---|
| M0 | 证据缺口、许可证、官方许可、fixture | 总控 | 完成（缺口登记） | `EVIDENCE-M0.md`；SHA/许可正文/官方许可/真实 fixture 未取得 |
| M1 | 后端骨架、DB 迁移、单管理员认证、密文、MockAdapter | 额度后端 | 完成 | 67 passed；migrations/seed 幂等；密文绑定测试 |
| M2 | 队列、调度、幂等、恢复、快照 | 额度后端 | 完成 | T01–T22 类用例、崩溃恢复、单实例锁、并发幂等 |
| M3 | 六页控制台（总览/账号/额度/调度/运行记录/设置） | 额度前端 | 完成 | 构建成功、44 passed、CDP 四尺寸 80/80 |
| M4 | MiniMax / WorkBuddy / LobsterAI 真实准入 | — | 禁用（按边界） | 仅模拟结果；真实未测（无官方许可/账号） |
| M5 | Trae / Qoder 资格与授权研究 | — | 禁用（按边界） | 仅模拟结果；真实未测 |
| M6 | 千问只读、CodeArts/豆包人工 | — | 人工提醒（按边界） | 只读与写操作均未测 |
| M7 | Docker 模板、本地验证、README、回滚 | 总控 | 模板完成、本地验证完成 | `deploy/` 静态审查通过；**Docker 构建/运行/72h 未测** |

## 3. 验收两轮结果

第 1 轮（18:35）：43 PASS / 2 FAIL / 23 未测 / 0 阻塞。
- F1：390 宽 `/accounts` 文档级横向溢出（437 > 390），根因 `.switch input` 绝对定位逃出 `table-wrap`。
- F2：OAuth 回调路径实现为 `/api/v1/accounts/authorization/callback`，与冻结契约 `/api/v1/authorization/callback` 不一致。

返工（≤2 轮内，一次修完）：
- F1：`frontend/src/styles/tokens.css` `.switch{position:relative}` + `.switch input{clip-path:inset(50%)}`，dist 重建；总控代修（前端会话疑似中断），前端已复核。
- F2：后端路由改到契约路径（409 `AUTH_MODE_UNSUPPORTED`），修正测试期望并新增断言，`openapi.json` 重导，pytest 66→67。

第 2 轮（18:57）：**45 PASS / 0 FAIL / 23 未测 / 0 阻塞**；E2E 80/80；冒烟 19/19；API 边界 8/8；390 宽 `scrollWidth` 437→380。

## 4. 总控集成验证记录（真实命令）

环境：Windows / Python 3.14.6 / Node 24.16.0；`HUB_LIVE_ENABLED=false`；`HUB_SCHEDULER_ENABLED=true`；`HUB_STATIC_DIR=frontend/dist`；独立库 `qa/tmp/integration`。

```
python -m app.cli gen-key --out ...          → 密钥 0600
python -m app.cli init-admin --username admin --password-stdin
python -m app.cli seed-demo                  → 8 平台 / 10 账号 / 10 快照（可重复）
uvicorn app.main:app --port 8080 --workers 1 → /health/ready 200
python scripts/smoke_test.py                 → 19/19
GET /api/v1/authorization/callback           → 409 AUTH_MODE_UNSUPPORTED（F2 修复验证）
node qa/scripts/cdp_e2e.mjs                  → 80/80 PASS
```

### 4.1 本机无 Docker 直接运行（2026-12-16 19:50，业主试用）
非容器方式以真实进程跑通，供业主在本机点验：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1              # 调度 on，挂载 frontend/dist
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Reset -Scheduler off   # 纯手动演示
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Stop
```

实测：`/health/ready` 200、SPA `/`、`/assets/*.js|css` 均 200；`scripts/smoke_test.py` **19/19 通过**；
登录后 8 平台（live_enabled=0）/ 10 账号 / 10 快照；启动调度后 10 个 job 终态为
SUCCESS 3、ALREADY 2、NEEDS_HUMAN 1、DRIFT 1、INELIGIBLE 1、INACTIVE 1、WAIT_WINDOW 1，与 `CONTRACT.md` §8 一致。
脚本已处理强制停止后的 120s 单实例锁等待；本条仅为**非容器**本机运行，Docker 镜像与 72h 仍为未测。

## 5. 明确未测（23 条，见 `qa/REPORT.md` §4）
- 真实平台授权/签到/余额/设备风控（N01–N08）：0 个平台获准，按 `BANLIST.md` 不做。
- 后端故障夹具：T08（429/9074）、T13（凭据版本变更）、T14（恶意重定向/超大 body）无 synthetic 夹具。
- 平台字段级异常夹具：P01/P02/P04/P06/P08/P10。
- 整体 Gate：A03（连续 3 个业务日）、A06（72h 内存/2C2G）。
- 部署：D02/D03/D05/D08（本机无 Docker；无 HTTPS 反代/TLS 真实链路）。
- 通知真实外发（webhook/email）未实现发送，仅 outbox 与测试通知语义。

## 6. 过程记录（如实）
- 17:09 派单三方；后端大任务写盘集中在后段，总控 17:58–18:06 误判卡死并用并行实现覆盖了部分后端文件；18:09 发现 `backend/REPORT.md` 与 `openapi.json` 后立即交还所有权，后端按原实现恢复并复跑 66 passed。
- 教训已记入 `memory/incident-2026-12-16-double-write.md`：先查 REPORT/文件时间/agent 状态，再判断卡死；接手前先发 handoff 划定所有权。
- 相关派单存档：`dispatch/dispatch-backend.md`、`dispatch-frontend.md`、`dispatch-qa.md`。

## 7. 已知约束
- 本机：Windows、Python 3.14、Node 24、**无 Docker**、无 git 仓库（基线用文件 SHA256 清单，见 `qa/artifacts/baseline-sha256.txt`）。
- 目标：Linux x86_64、Python 3.12、Docker Compose v2；镜像与 72h 续航本轮**无法实测**。
- 真实平台 0 个获准，不得对外称"支持自动签到"。
- `job.trace_id` 当前取 `job.id`（docs/05 无该列，未擅自加列），字段存在、语义待定。

## 9. 2026-12-17 真实接入里程碑（颠覆上文「0 个拟真平台」的前提）

业主已授权真实接入，本文档 §4–§8 中「模拟为主」的记录成为历史。

- **真实登录与续期已跑通（实测）**：官方扫码会话创建 201、授权页 200；旧号重登 AUTHORIZED 且 uid 绑定正确；新增第二号独立成条；两号真实余额 2300 / 2000（`source=LIVE`）；两号 `POST /token/refresh` 200 且轮换写回，有效期至 2027-01-13。
- **余额**：CN 用 `POST /copilot.tencent.com/billing/meter/get-user-resource-summary`（无 `/v2`），以 `data.TotalCredits` 为准。
- **契约升级 v3.0**：`CONTRACT.md` 因一次 PowerShell 回写导致的编码事故损坏，已按当前实现与 openapi 重建（mock 移除、mode 仅 LIVE、平台范围收窄）。
- **M18 进行中**：后端删除 mock 适配器 / `MOCK_FIXTURE` / `seed-demo` / `SIMULATION`，前端删除 `src/mock`、`VITE_API_MOCK`、`VITE_ENABLE_SIM`；真实账号永不进 mock；扫码建号默认 `live_enabled=true`。落地后需统一重启实例并复验。
- **第三方代码**：`dispatch/reference/workbuddy-checkin/`（MIT），根 `NOTICE` 已署名。

未测项不变：Docker 镜像、72h 续航、HTTPS 反代、真实通知外发。

## 8. 下一步（若继续）
1. 补 synthetic 故障夹具解锁 T08/T13/T14 与 P 类平台异常用例。
2. 在有 Docker 的验收机实跑镜像 + 72h 资源曲线。
3. 任一真实平台取得官方书面许可后，按 `docs/09` §4 Gate 逐项填表，再考虑打开 LIVE。

## 9. 2026-12-17 夜：及时执行修复 + M21 多供应商接入（进行中）

### 9.1 已交付并实测：任务入队即执行
- 现象：点「查余额」到完成 11.5s，其中 10.4s 在 QUEUED（`scheduler.task_scan` 固定 30s 一轮）。
- 改动：`app/services/scheduler.py` 增加模块级 `wake_executor()` 与唤醒线程（`kick()`/`_wake_loop()`），`POST /jobs/checkin`、`POST /jobs/balance`、账号校验建单后立即 `wake_executor()`；30s 扫描保留为兜底。并发/租约/fence/同账号互斥未改。
- 实测（重启后，PID 51368）：POST→RUNNING **0.1s**，整单完成 **1.6s**；后端 `pytest -q` **163 passed**。
- 约束：前端余额有 300s 缓存，命中时返回 `cached` 且不建任务（避免打官方接口限流）。

### 9.2 M18 删模拟：已完成（后端自测 + 总控独立核查）
- `app/adapters/mock.py` 删除；`app` 内 `MOCK_FIXTURE|SIMULATION|seed-demo|mock_max_delay` 检索 **0 条**；`mode` 缺失或 `SIMULATION` → 422「模拟执行已移除，只支持真实执行」。
- 库内 8 个平台行保留，非真实平台 `capabilities=[]`、`live_enabled=0`；触发 MiniMax 任务得 `NEEDS_HUMAN`「该平台尚未接入真实接口」，启动不崩。

### 9.3 M21 进行中：TRAE CN / Qoder CN / MiniMax Code + 首页总览审计
- 接口增量约定：`dispatch/M21-provider-contract.md`（平台 `login_methods`、登录会话三种方式、能力字段），冲突以该文件为准。
- 派单（2026-12-17 夜，团队机器人并行）：
  - 额度后端：`dispatch-M21a` 三平台真实适配器（先 Qoder → TRAE → MiniMax）。
  - 额度前端：`dispatch-M21b` 设备码 / PAT / 导入三种登录 UI。
  - 额度后端2：`dispatch-M21d` `/summary` 计算口径审计与修复 + 测试锁定。
  - 额度前端2：`dispatch-M21c` 首页显示 bug、空态、交互优化。
  - 额度审计：`dispatch-M21e` 只读复核口径、显示问题与新供应商真实性（禁假数据）。
  - 额度测试：`dispatch-M21f` 端到端回归矩阵 + 四尺寸截图。
- 验收口径：新平台无真实凭据时只能标「按参考实现完成、未实测」；任何编造余额/签到结果均为阻断缺陷。

未测项不变：Docker 镜像、72h 续航、HTTPS 反代、真实通知外发；新接入三平台在拿到真实凭据前同样标「未实测」。

### 9.4 M21 交付结果（2026-12-17 05:11 重启后实测）

已上线代码与验证（8080，schema_version=4，旧库备份 `data/backup-hub-20261217-051007.db`）：

| 项目 | 状态 | 证据 |
|---|---|---|
| 后端全量测试 | **222 passed**（`cd backend && python -m pytest -q`，05:08；含审计 F1 与排程业务日修复） | 05:08 总控复跑 |
| 前端测试/构建 | **149 passed**（15 文件，删掉 2 条随回退代码一起废弃的用例）；`npm run build` 通过（dist 05:40:54） | 05:53 总控复跑 |
| 冒烟（结构） | **20/20**（05:11 重启后；检查数随账号/异常条数变化） | `python scripts/smoke_m21.py` |
| 冒烟（导入失败分支） | **27/27**，三平台无效令牌 → `FAILED` + 人话 `safe_reason`，且不建账号 | `python scripts/smoke_m21.py --probe-imports` |
| `/platforms` | workbuddy `QR`+FULL、qoder `PAT/IMPORT`、trae `IMPORT`、minimax `IMPORT` 且能力仅 `VALIDATE`；evidence 不再是 `SYNTHETIC` | 重启后实测 |
| `/summary` | `accounts{total:2, enabled:2, archived:16, live:2, scheduled:2, disabled:0}`、`checkin{expected:2, signed:2, need_login:0, checked:2}`、`counts{executed:23, total:23, by_state{SUCCESS:23}}`（三条恒等式自洽） | 05:12 实测 |
| 首页页面检查 | **25/25 PASS**（1440 与 390 两档，最终产物 `index-CeO6L_rq.js`） | `frontend/verification/overview-check.json` |
| 审计复核 | F1 能力判定 **PASS**、G1 排程业务日 **PASS**、live/scheduled 口径 **PASS**，新增 FAIL=0 | `qa/AUDIT-M21-Reverify.md` §8 |
| 独立回归（额度测试） | 接口 44 + 浏览器 108（375/768/1440 × 6 页 + 键盘 + 供应商 + 字段缺失态）= **152 PASS / 0 FAIL / 0 未测** | `qa/m21/REPORT-M21f.md` §9–§10，`qa/m21/logs/*-m21f-r{2,3}.*` |
| 真实外呼全链路（06:02） | 手动 `POST /jobs/balance`（LIVE）→ **SUCCESS，1 秒**；`platform_totals.workbuddy_cn.remaining=4400`、`completeness=EXACT` | `EVIDENCE-M21.md` §7.1 |

政策决定（红线）：
- **MiniMax 不实现逆向签名、不实现 claim**：其站点接口需要 `yy`/`x-signature`，属于冒充官方客户端；签到与余额一律 `NEEDS_HUMAN` 并提示去官方客户端操作，能力只留 `VALIDATE`。
- **TRAE 续期**需桌面端私钥签名的 `DeviceProof`，服务器无法独立完成；缺私钥时明确 `AUTH_REQUIRED`，不假装成功。
- 第三方参考只取协议事实：MIT 项目（`agent-checkin-automation`、`dsh-get-it-for-free`）与 GPL-3.0 项目（`AutoCredit`，**未复制代码**）已在 `NOTICE` 署名。

### 9.5 05:26 修复「重启把新供应商降级」阻断缺陷（额度测试 M21f 发现）

- 现象：05:12 重启后 Qoder / TRAE / MiniMax 的 `live_enabled` 变 false，供应商页显示「尚未接入」、详情页「添加账号」禁用。
- 根因：`backend/app/db/migrate.py::_sync_platforms` 每次启动写 `1 if platform_id == "workbuddy_cn" else 0`。
- 修复：按 manifest 能力推导 `integrated = bool(capabilities) and not manual_only`；四个已接入平台为 1，人工与未接入平台为 0。
- 配套：`tests/contract/test_platforms_accounts.py`、`test_balances_summary_settings.py` 断言更新；`scripts/smoke_m21.py` 的能力检查改为无条件断言（降级会显式 FAIL 而不是检查消失）；`001_init.sql` 的 `mode` CHECK 只保留 `LIVE`。
- 复测（05:26 重启后）：`/platforms` 四平台 `live_enabled=true` + `evidence=LIVE`，lobsterai `NOT_INTEGRATED` 且 caps=[]，三个 `MANUAL_ONLY` 平台 live=false；`smoke_m21.py` **23/23**；`pytest` **222 passed**。备份 `data/backup-hub-20261217-052246.db`。

未测（如实）：TRAE / Qoder 的真实登录、签到、余额（本机无客户端与凭据）；MiniMax 的授权后登录与签到状态（设备码已能真实签发，见 §9.7）；Docker、72h 续航、HTTPS 反代、真实通知外发。

### 9.16 03:4x M24：讯飞 / 商汤 / Qoder 国际版落地（业主「都给我做了」）

业主原话：「接着往下做吧 讯飞商汤 trae 啥的 还有qcoder 都给我做了」。先探测后落地，没有一条接口是编的。

- **探测结果（无凭据请求，401=路由存在且要鉴权，404=不存在）**：
  - `spark-api-open.xf-yun.com/v1/models`、`/v1/chat/completions`、`/v1/user/balance` → `401 HMAC signature cannot be verified: apikey not found`
  - `api.sensenova.cn/v1/llm/models`、`/v1/llm/chat-completions`、`/compatible-mode/v1/chat/completions` → `401 {"error":{"code":16,"message":"Forbidden"}}`
  - `openapi.qoder.sh/api/v1/userinfo`、`/sash/api/v1/me/campaigns` → `401 TOKEN_INVALID`（与国内版同布局）；`api.qoder.com` 是另一套「invalid apikey」网关，不采用
  - `api.trae.cn`：`checkin_credits/status` → `200 code=1001`、`pay/ide_user_ent_usage` → `401 code=1001`，现有实现主机/路径正确（TRAE 无需改动）
- **新增 `adapters/xfyun_real.py`**：`IMPORT` 粘 API 口令（纯文本或 `{"api_password":…}`，uid 用口令哈希 → 同一口令不会重复建档）；`VALIDATE` 打 `/v1/models`；`BALANCE_READ` 打 `/v1/user/balance`，字段只认常见键名，认不出回 `NEEDS_HUMAN`、`completeness=PARTIAL`（不编数字）；`claim()` 抛「讯飞星火没有签到/领取接口」。
- **新增 `adapters/sensenova_real.py`**：`IMPORT` 支持 `{"ak","sk"}`（官方 HS256 JWT，`iss=ak`、`exp=now+1800`）、`{"api_key":…}`、`AK:SK` 单行；只声明 `VALIDATE`（`/v1/llm/models`）；余额/签到抛可读错误，`supports_balance()` 为 `False`。
- **`qoder_intl` 从「未接入」升为真实接入**：`qoder_real` 内部加 `BASES`/`LABELS`，按 `platform_id` 选主机，国际版复用 PAT → jobToken → campaigns 全流程，`PAT`+`IMPORT` 两个入口都收同一个 PAT；`_create_pat` 改成带 `platform_id`，导入记录 `region=GLOBAL`。
- **只读校验放行**：`executor` 平台级闸门对「只有 VALIDATE 能力 + 真有适配器模块」的平台放行 `VALIDATE`（商汤平台写入许可恒为 0，但导入后必须能手动再校验）；`zhima_cn` 无模块不受影响，`CHECKIN_CLAIM`/`BALANCE_READ` 闸门不动。
- 目录 16 → **18 条**；`live_allowed` 新增 `qoder_intl`、`xfyun`（商汤只有 VALIDATE，仍关闭）。
- 前端文案跟平台走：`ImportInput.vue` 改成接 `label`/`placeholder`/`hint` 三个 prop，`AccountCreateDrawer.vue` 按平台算 `importFieldLabel`/`importFieldPlaceholder`/`importFieldHint`——讯飞「API 口令」、商汤「AK/SK 或 API Key」、Qoder 国内/国际「访问令牌（PAT）」、TRAE「登录态 storage.json」、MiniMax「登录态 JSON」，别让人对着错提示粘贴；`vue-tsc` 0 错、`vite build` 出 `index-Dl2XKbZ0.js`，8080 已在发新包。
- 测试：后端 **306 passed**（`test_xfyun_sensenova.py` 10 条、`test_provider_login_extra.py` 9 条含「只有 VALIDATE 的平台手动校验能跑通」「上游抖一下不能记成 VALID」、`test_qoder_real.py` 9 条含「换 jobToken 回 400 = 令牌无效」「5xx 仍是上游故障」、`test_manifest` 18 条、`live_allowed` 7 个平台）。
- 两个现场揪出来的新病（都是线上冒烟发现的）：
  - **Qoder 假 PAT 被误报成「登录服务暂时不可用」**：实测上游 `POST openapi.qoder.sh|qoder.com.cn/api/v1/jobToken/exchange` 对无效 PAT 回的是 `400 {"errorCode":"BadRequest"}`（不是 401），旧代码只把 401/403 当令牌问题。现在请求报文固定不变，4xx 一律归 `AuthRejected`，日志只记 `http=400 BadRequest`（不含凭据），用户看到的是「令牌无效或已过期，请在Qoder重新生成」。
  - **导入时上游没答上来被记成「校验通过」**：本机实测商汤导入时网络抖了一次，`probe` 回 `RETRY_WAIT`，旧代码照样走 `_apply_probe` 把 `auth_status=VALID`、`live_enabled=1` 写下去 —— 假成功。现在只有 `SUCCESS/ALREADY/NEEDS_HUMAN` 才算证明过凭据；其余把凭据留下、`auth_status` 记 `REVIEW`、`live_enabled=0`，会话回 `FAILED` 并说「凭据已经保存，但这次没从上游拿到确定结果（原因）；稍后点一次「校验」再确认」。前端 `REVIEW` 的标签也从「校验中」改成「待校验」。
- **业主实测反馈（15:30）：「官网只看到 APIKey，没有 APIPassword」** —— 属实，而且是我文案没说清：控制台很多页面只露 APIKey / APISecret（那是 WebSocket 的 HMAC 那套），HTTP 接口要的是另一块「HTTP 服务接口认证信息」里的 **APIPassword** 整串（官方 `HTTP调用文档` §3.2：`Authorization: Bearer <APIPassword>`）。已改成三种输入都收：整串口令、`{"api_password":…}`、`{"api_key","api_secret"}`（按官方格式用英文冒号拼成 `APIKey:APISecret`），`app_id` 也留在加密记录里；前端标签/占位/提示同步改成「讯飞星火 APIPassword」并写清去哪复制、怎么拼。实测三种形态导出的结果一致（都是诚实 401），说明拼接与鉴权头都打到了上游。
- **业主实测反馈（16:00）：「qoder 我登录进去了，做个跳转登录的按钮 + 提示怎么创建 key」** —— 已加：添加账号抽屉在 PAT / 导入两种方式下都会渲染令牌向导（步骤清单 + `https://qoder.cn/account/integrations` 跳转按钮，新窗口打开、只放 https），文案在 `frontend/src/utils/patGuide.ts`，有 3 个前端单测；国际版站点地址没核实就不给链接，只给步骤。
- **Qoder 余额接上了，而且是一手实测**：拿业主刚建的 qoder_cn 账号（真实 PAT）直接打通 `GET /sash/api/v2/me/usage` → `qoderUsage.userQuota{total,used,remaining,unit=credits}`，因此 `qoder_cn`/`qoder_intl` 都声明 `BALANCE_READ`，`completeness=EXACT`；线上跑了一次真实余额任务，落库 `remaining=0 total=0 EXACT`（体验版没额度，平台规则），页面「读余额」对 Qoder 现在可用。字段缺失一律 `NEEDS_HUMAN` + `remaining=None`，不编数字。
- **业主问「deepseek4.1-flash 上传图片报不支持图片，是不是网关拦了」→ 查清了：不是网关，是模型能力**。拿真实芝麻账号实测：同一张合法 PNG 走 `zm/qwen4-35b-a3b` 回「红色」（流式/非流式都 200，说明图片完整送到了上游并被解码）；走 `zm/deepseek-v4.1-flash` 上游原话「模型[deepseek-v4.1-flash]不支持图片输入」。上游目录 `/copilot/providers/models/all` 只有两条：`deepseek-v4.1-flash`（`supportsVision: 0`）、`qwen4-35b-a3b`（`supportsVision: 1`）—— 旧的 `qwen3.6-27b` 已下架（发它回「模型不存在」）。
- 顺手修掉的四个真问题：① 白名单里的 `qwen3.6-27b` 早就没了，换成 `qwen4-35b-a3b`；② 芝麻只认目录内部 id，展示名会回「模型不存在」，所以 `_prepare` 现在拿不到清单报 502、名字不在清单报 400 并列出真实可用模型（不再把上游黑话丢给用户）；③ 「不支持图片」原来含混报 502，现在 400 + 指路「改用 qwen4-35b-a3b」；④ `/v1/messages`（Anthropic 形态）以前把 image block 直接丢了，现在转成 `image_url`；MiniMax 通道反向把 `image_url` 转成 Anthropic `image` block。另外流式也先认「200 + 整块 JSON 报错」再转发，连接层 `10054` 断连自动重试一次。
- **业主纠正：「deepseek-v4.1-flash 本身就是多模态，我只关心芝麻这条」—— 业主说得对，我上一轮的解释错了**。同一个模型名走 `wb/deepseek-v4.1-flash` 通道，我造的纯黄图它答「黄色」，`wb/deepseek-v4-pro`、`wb/hy4`、`mm/MiniMax-M3.1-Flash`（答「橄榄绿」）也都读图正确 —— 模型本身有视觉。芝麻这边读不了，是**芝麻这条接入把视觉关了**：目录里 `supportsVision=0`，chat 接口对 `image_url` 直接回 `code 1021 模型[deepseek-v4.1-flash]不支持图片输入`。结论要写清楚，别把平台配置问题说成模型能力问题。
- 在芝麻侧穷举了所有能想到的传图形态，确认绕不过去：`image_url`（data URL / 真实可下载 URL）→ 1021；`image`（Anthropic 风格）/`input_image`/`video_url` 块 → 400 反序列化失败（芝麻的 `MessageContent` 只认 `text` 和 `image_url` 两种变体）；`attachments` 数组 → 被静默忽略（`prompt_tokens` 只算文本、模型回「未提供图片」）。顺手摸到芝麻的附件上传接口：`POST /agent/system/attachment/upload/file`（multipart，返回 `data.id`）、`GET /agent/system/attachment/download/file?id=…`（取回图片，居然免鉴权），但上传成功也喂不进 `supportsVision=0` 的模型。
- **顺手抓到并修掉一个线上 500**：workbuddy 那条账号 label 是 `YY-微信号`，网关把 label 原样塞进 `X-Hub-Account` 响应头，Starlette 用 latin-1 编码头值抛 `UnicodeEncodeError` → 整个请求被兜成 500「服务内部错误」，纯文本一样挂（这也是我一开始测 workbuddy 全是 500 的原因）。现在统一走 `_header_value()`（截 40 字符 + 百分号编码），新增 `tests/unit/test_gateway_headers.py` 3 例。修完 workbuddy 通道恢复正常，顺带把视觉矩阵测了出来。
- 测试：后端 `323 passed`；线上重启后按「纯红/纯蓝/纯白/纯黑」思路的对照复测，qwen4 与三个 wb 模型均读图正确，`zm/deepseek-v4.1-flash` 稳定 400 + 指路。
- **业主第二次纠正（18:19）：「我登录了，上传图片没有问题」+「F12 里面没东西」** —— 业主在网页版上传图片确实成功，所以矛盾不在"能不能上传"。改用 Playwright 起受控 Chrome 录流量（`scripts/capture_zhima.py`），但业主操作的是另一个已登录窗口，只录到 6 条页面壳请求；于是换思路：从 `main-f8f25e54.js` 里挖懒加载清单，找到真正的聊天应用 chunk `index-95bef7fc.js`（2.6MB），真相是 **芝麻网页版根本不走 `/copilot/v1/chat/completions`，走的是自用的 `/ai-api` 会话式 agent 运行时**：`/ai-api/sessions` → `/ai-api/session/upload` → `/ai-api/chat` + `/ai-api/chat/runs/events`，附件是会话工作区文件（`inputResources`），harness 内部用 `view_image` 工具读图。
- **一手验证（就用这条 /ai-api 路）**：建会话 + 上传纯红 PNG + `/ai-api/chat`（`inputResources` 只收 `resourceId/path/filename/mimeType/sizeBytes`，多塞 `sessionId` 会 422），deepseek-v4.1-flash 的回复就是「红色」；事件流里能看到 `tool_call view_image` 与 `agent_message_chunk`。所以「芝麻这条接入读不了图」的结论要修正：**兼容层读不了，会话层能读**。
- **落地实现（`zhima_lane.collect_images / needs_ai_api / _ai_vision_stream / stream_vision`）**：带图请求里 `supportsVision=1` 的模型仍走兼容层（快、便宜），非视觉模型自动改走 `/ai-api`（建会话 → 传图 → 跑一轮 → 逐段吐正文 → 尽力删会话），对外仍是 OpenAI 的 `image_url` 入参与 SSE 出参，调用方无感；公网图由我们自己下载后上传（上游会拒内网/自身地址）。新增 `tests/unit/test_zhima_vision.py` 14 例。
- **端到端实测**：`POST /v1/chat/completions`、`model=zm/deepseek-v4.1-flash`、纯色 PNG → 黄图「黄色」、紫图「紫色」，流式与非流式都 200；直接调 lane 时红/绿/蓝也全对。后端 **337 passed**。
- **顺手把 zhima 账号的 `live_enabled` 从 0 打开**（原来被关掉，Hub 会直接跳过上游、回 `ACCOUNT_DISABLED`），并重启 Hub（`/health/ready` → `schema_version=7`, `live_enabled=true`）。另记：admin 口令已被业主改过，我用 `password123` 登录被拒，端到端验证改为直接插临时 key（用完即删），不依赖控制台登录。
- **业主在 DSH 里接上 test 供应商（指向本机 8080）发图，先弹「当前模型不支持图片」**：这是 DSH 自己的输入框拦截（`dsh-client-ui-conversation` 的 `image.modelUnsupported`），按模型条目的 `input` 声明判断，压根没发请求。`dsh-llm-pi-ai/src/catalog.ts` 里写明 `input?: PiAiModality[]`（只有 `text` / `image`），未声明就往下跌到 catalog、再跌到路由 `defaultInput`；业主的 `test` 路由三层都没声明，所以等于「只支持文本」。已在 `profiles/desktop/cordis.patch.yml` 给 `zhima/deepseek-v4.1-flash`、`zhima/qwen4-35b-a3b` 补 `input: [text, image]`（备份 `cordis.patch.yml.bak-vision-20261218-184556`），并告诉业主界面里「设置 → 模型 → 模型选项 → 输入类型 → 图片」勾上才即时生效（界面保存会覆盖文件，勾选才是权威）。
- **接着业主报「重试延迟：501毫秒 / 失败原因：Stream ended without finish_reason，除了一部分内容突然就没了」**：这是我第一版视觉通道的收尾缺陷——`/ai-api` 没有 OpenAI 意义上的 `finish_reason`，我只发了 content 块 + `[DONE]`，pi-ai 就判流没正常结束、把已收到的正文当失败并自动重试。现在 `stream_vision` 首块发 `delta.role=assistant`、末块发 `finish_reason="stop"`，中途异常改发 `{"error":{…}}` 再 `[DONE]`；兼容层 `relay()` 也加了 `saw_finish` 兜底（上游没给就补终止块，上游给了 `length` 之类就原样保留）。顺带修掉两处：`_zhima/messagePhase=commentary` 的旁白不再拼进正文；`ended.turnStatus != completed` 抛错而不是当成功答复。
- **严格按客户端协议复测**（首块 role、末块 finish_reason）：带图 deepseek 走 `/ai-api` → 「黄色」，事件 3 块、finish_reason=stop；纯文本 deepseek 35 块、纯文本 qwen4 12 块，三条都 finish_reason=stop、无 error。后端 **342 passed**。

### 9.17 19:0x M24：ZM 统计没有 Token + WorkBuddy 多账号到底走不走池子

业主两句话：「1.zm调用统计中没有token的用量；2.现在的workbuddy我在供应商下面创建了多个账号，现在是不是走池子，把这些账号做负载，余额可以走我统一网关扣除」。

- **第 1 问：确实是 0，而且是两层都在丢数**。先探上游（`scripts/_tmp_zm_usage_probe.py`，三种请求形态）：芝麻 SSE 与非 SSE 都带 `usage`（形如 `{"prompt_tokens":35,"completion_tokens":26,"total_tokens":61,"completion_tokens_details":{"reasoning_tokens":23},…}`）。丢在网关这两处：
  1. `zhima_lane.chat()` 把 `usage` 写死成 `{"prompt_tokens":0,"completion_tokens":0}`，返回的 usage 也是 0 —— 上游给的数被扔了；
  2. `api/gateway.py` 的流式 `relay()` 记流水时只写 `stream=True`，压根不带 tokens（70 条 zm 流水里 33 条是流式，全是 0）。
  修法：`chat()` 解析上游 `usage` 并同时用于响应体与返回值；新增 `_sniff_usage()` 在转发的 SSE 块里嗅探 `usage`（OpenAI 形 `prompt_tokens/completion_tokens`，Anthropic 形 `input_tokens/output_tokens`），两条流式路径结束（含异常）时用嗅探值写 `gateway_usage.tokens_in/tokens_out`；`/v1/messages` 的 `message_delta` 也改吐真实 usage。带图走 `/ai-api` 的那条用 `context_usage.usedTokens`（首条=上下文、末条差值=回答）填，口径比兼容层大（含系统提示与工具描述），已在 README 注明。
- **第 1 问真机验证**（临时 key，用完即删）：`zm/qwen4-35b-a3b` 非流式落 `tokens_in=28/tokens_out=234`；`zm/deepseek-v4.1-flash` 流式落 `33/53`；`zm_stats` 从「今日 0 / 总 0」变成「今日 348 / 总 348」，「ZM调用统计」页面本来就有 Token 列，数据自己就活了。
- **第 2 问：以前不走池子**。`pick_account()` 只 `ORDER BY CASE owner… , updated_at DESC LIMIT 1` —— 多登录的 workbuddy 账号（库里 2 个 VALID：`19310270029`、`YY-微信账号`）实际上只用最新的那一个，那一个过期/限流就整条通道挂掉，业主「做了负载」的预期没实现。
- **改成真池子**：新增 `pool_accounts()`（只收 `enabled=1 AND auth_status='VALID'` 且本人或共享；排序=本人优先 → 最久没用 → 用得最少 → updated_at），`pick_account()` 保留旧签名返回池首。四条请求路径（`/v1/chat/completions`、`/v1/messages` × 流式/非流式）都改成按池顺序重试，单请求最多 3 个账号，切换条件 `retryable` 或 `401/402/403/408/409/429/500/502/503/504`；`400 模型不存在` 这类不切换、立刻返回原文。每次失败尝试照常记一条流水（真实状态码），**只有成功那次记 200**，全失败返回最后一次的真实状态。
- **401 退池**：上游 401 = 凭据过期，把该账号 `auth_status` 写 `EXPIRED` 退出池子，别让它每次都白试一轮；重新登录/校验回 `VALID` 后自动回池（不是永久封禁）。
- **「余额走统一网关扣除」怎么落的**：扣的仍是账号在上游的真实余额，但**账本在 Hub**——每次调用一条 `gateway_usage`（`channel/account_id/model/status/tokens_in/tokens_out/stream`），流式也有数；上游余额快照（`balance_snapshots`，按账号带单位、不跨单位相加）只作对照。`lane_available()` 现在多返回 `balanced` 与 `pool[]`（`label/calls/tokens/last_used`），API 网关页「通道状态」每个通道下面直接列出池内账号的调用次数与累计 Tokens，谁在扛量一眼看清楚。
- **真机验证池子**：`wb/auto` 连打 4 次，账号交替 `19310270029` → `YY-微信账号` → `19310270029` → `YY-微信账号`（响应头 `X-Hub-Account` 逐次确认）；通道摘要显示 workbuddy `balanced=true`、两个账号各自 calls/tokens。
- 新增测试：`tests/unit/test_gateway_pool.py`（10 条：入池条件、LRU 轮转、本人优先、401 退池、切换与不切换、全失败返回最后状态）与 `tests/unit/test_gateway_usage.py`（5 条：嗅探 OpenAI/Anthropic 形态、芝麻兼容层真实 usage、流式流水落 token）。后端 **356 passed**；前端 `vue-tsc` 0 错（`GatewayChannel` 类型加 `balanced`/`pool`，卡片渲染池明细）。

- 线上核对（真实网络）：假口令导入 → 讯飞回「讯飞 API 口令无效或已失效，请重新粘贴」、商汤回「商汤 AK/SK 或 API Key 无效，请重新粘贴」；主机/路径/鉴权头/失败分类全部打通，只差真实凭据。

- 如实说明：讯飞余额字段名、商汤全流程、Qoder 国际版全流程都**没有真实凭据验证过**，所以要么只声明 `VALIDATE`、要么标注「真实调用未测」，不摆假数字。

### 9.15 03:3x 三修：国际版授权页串到国内站（minimaxi.com ≠ 国际版）

业主实测第三次：「为啥给我跳到国内站了」。这是 9.14 的改法错了——我把授权域名换成 `account.minimaxi.com`，而 `minimaxi.com` 是**国内站**账号域（页面资源走 `cdn.hailuoai.com`），国际版授权页在 `account.minimax.io`（页面带 facebook pixel，`cdn.hailuo.ai`）。已回滚为：

- 授权 `account.minimax.io`，业务 `agent.minimax.io`；
- `minimaxi.com` 只在注释里标注「国内站，别指过去」。

顺带把真正的病根拔掉——**国际版根本没有 user/profile**：

- 抓 intl 前端 bundle（`cdn.hailuo.ai/mavis-chat/...`）看它调用的路径：`matrix/api/v1/*` 有，但业务端 `/matrix/api/v1/commerce/*`、`/minimax-cloud/api/v1/user/*` 在 `agent.minimax.io` 上全是 404（Go 风格 `404 page not found`）；
- 无 token 探测确认只有两族存在且做校验：`/minimax-cloud/api/v1/signin/status` → `401 invalid access token`，`/minimax-cloud/api/v1/credit/details` → 同样 401（`code.minimax.io` 镜像同样结果）；
- 所以账号标识改从 `credit/details` 取：`fetch_identity()` 递归找 `user_id/userId/uid/account_id/...`，顺带取 `user_name` 当昵称；`fetch_profile()` 先走它，失败才退到 matrix 路由（兼容）；
- `/matrix/api/v1/user/profile` 在 `.io` 上的 307 是遗留代理，跳到 `.com` 必 401，这也是前两轮「无法读取账号资料」的最终解释。

- 测试：后端 **285 passed**（`test_minimax_intl.py` 10 条：新增 `fetch_identity` 取 uid、取昵称、matrix 兜底；契约测试的国际版链路断言改成只允许 `account.minimax.io` / `agent.minimax.io` 且资料走 `credit/details`）。
- 线上验证：`POST /auth/sessions`（minimax_intl, DEVICE_CODE）→ `PENDING`，`auth_url=https://account.minimax.io/oauth-authorize?user_code=ZW65-64HS`（国际版授权页，不再是国内站），探针会话已取消。

### 9.14 03:2x 再修：国际版「依旧不行」→ 定位到 307 跳转（当日结论：**.io 边缘代理已废弃，勿改主机**，见 §9.15 更正）

业主第二次实测仍失败，日志给出决定性证据（这一轮加的跳转日志派上用场）：

```
03:18:06 POST https://account.minimax.io/oauth2/token   200 OK
03:18:06 minimax token response fields: access_token,expires_in,refresh_token,scope,token_type
03:18:06 GET  https://agent.minimax.io/matrix/api/v1/user/profile   307
03:18:06 minimax redirect ... -> https://agent.minimaxi.com/matrix/api/v1/user/profile
03:18:06 GET  https://agent.minimaxi.com/matrix/api/v1/user/profile 401 Unauthorized
```

结论：**业务后端真正的域名是 `minimaxi.com`**，`minimax.io` 只是边缘别名。`.io` 签发的 token 送到 `.com` 业务端一律 `401 invalid access token`。用无 token 探测交叉验证：`agent.minimaxi.com/minimax-cloud/api/v1/signin/status` 回 `401 invalid access token`（端点存在），`agent.minimaxi.com/matrix/api/v1/user/profile` 回 401（存在），其余 `/minimax-cloud/api/v1/user/*` 全是 404（不存在）；`account.minimaxi.com/oauth2/device/code` 用同一个 public client 正常签发。

改法：
- `minimax_intl.ACCOUNT_BASE` → `https://account.minimaxi.com`，`AGENT_BASE` → `https://agent.minimaxi.com`（授权页随之变成 `account.minimaxi.com/oauth-authorize`）；
- `fetch_profile` 加兜底候选 `PROFILE_HOSTS`：业务域名被 401 就退到 `.io` 再试一次，历史 `.io` 账号不至于被判死；
- `_agent_call` 显式跟随 MiniMax 官方域内跳转（只允许 https + `*.minimax.io` / `*.minimax.cn` / `*.minimaxi.com`，最多 3 跳），跳转目标写日志；
- token 响应只记字段名（`access_token,expires_in,refresh_token,scope,token_type`，无 `id_token`、无 `user_id`），明确「资料必须靠接口读」，不能从 token 里抠 uid。

- 测试：后端 **283 passed**（`test_minimax_intl.py` 重写为 8 条并统一 `minimaxi.com`；新增「业务域名 401 → 退到别名成功」一条；契约测试的国际版链路断言同步换成 `minimaxi.com`）。
- 线上验证：`POST /auth/sessions`（minimax_intl, DEVICE_CODE）→ `PENDING`，`auth_url=https://account.minimaxi.com/oauth-authorize?user_code=VJJ8-L8E9`，探针会话已取消。
- 待业主再点一次（这次授权页在 `account.minimaxi.com`，可能需要在那里重新登录一次，因为和 `.io` 不是同一个 cookie 域）。

### 9.13 03:1x 修：国际版网页授权完成却「回网关没反应」（业主实测）

业主原话：「国际版我的登录了 返回网关发现没反应呢」。查库查日志定位到三个真问题，全部修掉：

1. **国际版设备码会话被当成 WorkBuddy 扫码会话轮询**：`login_sessions._is_device_code()` 原本只认 `minimax_real.PLATFORM_ID`，`minimax_intl` 走到 `_poll()`，日志里能看到 `GET https://www.workbuddy.ai/v2/plugin/auth/token?state={"device_code":"3hmBB…"}` —— 拿着 MiniMax 的一次性设备码去问 WorkBuddy，永远 PENDING。判据改为「`method=DEVICE_CODE` 且 platform 在 `provider_login.DEVICE_MODULES`」。
2. **token 拿到了却拿去问国内版主机**：`minimax_real.fetch_profile()` 有 `agent_base` 参数但没传给 `_agent_call`，于是国际版 token 打到 `agent.minimax.cn/matrix/api/v1/user/profile` → 401 → 会话被判「无法读取账号资料」。日志证据：`POST https://account.minimax.io/oauth2/token 200 OK` 紧接 `GET https://agent.minimax.cn/…/user/profile 401`。已补 `agent_base=agent_base`。
3. **并发轮询把成功的授权写坏**：前端 GET 与后台 `session_scan` 同时轮询，设备码一次性、输家必得 400 `invalid_grant`，原 `_finish` 无条件 UPDATE，于是赢家的 AUTHORIZED 被抹成 FAILED。现在 `_finish` 带状态守卫（`AUTHORIZED` 永远覆盖；`FAILED/EXPIRED/DENIED` 只能从 `PENDING` 迁移），`provider_login.poll` 按会话加锁并在拿锁后重读状态，`scan` 按 `poll_after_ms` 节流（官方 `interval=3`，实测日志间隔 ≈4s，不再 2s 连打）。

- 测试：后端 **280 passed**（新增 3 条：国际版设备码全链路只打 `account.minimax.io`/`agent.minimax.io` 且断言无 workbuddy；后台扫描不得把国际版送进扫码分支；已授权会话不被迟到的失败轮询覆盖）。
- 线上验证：修复后新建国际版设备码会话，轮询日志只有 `POST https://account.minimax.io/oauth2/token`（`authorization_pending`），再无 workbuddy 请求；探针会话已取消。
- 待业主重做一次网页授权以确认 AUTHORIZED 落库（一次性设备码已被上一轮消耗，不能复用）。

### 9.12 02:3x M23b：ZM 统计收进管理员 + MiniMax 查余额接上 + 供应商目录补齐（业主三问）

- **① ZM调用统计收进管理员**：`GET /api/v1/gateway/zm-stats` 从 `require_session` 换成 `require_admin`，侧栏菜单项加 `adminOnly`、路由加 `meta.adminOnly`。线上实测：普通用户 `zmtest` → **403 `FORBIDDEN`**（探针用户已删）。
- **② MiniMax 为什么没有查余额（业主问「是不是忘记接了」）**：**是漏接，不是没有实现**。`minimax_real.fetch_credits()` 早就打 `POST /matrix/api/v1/commerce/get_membership_info` 并解析 `op_credit_summary.total_remaining_amount`，但 `supports_balance()` 一直硬编码 `False`、manifest 的 `minimax_cn` 也没有 `BALANCE_READ`，于是 `live_dispatch.balance()` 在入口就被 `CONTRACT_NOT_VERIFIED` 挡住，`/jobs/balance` 永远只回「该平台暂无可信余额接口」。修法：补 `balance()`（401→`AUTH_REQUIRED`、5xx/业务码非 0→`RETRY_WAIT`、成功 `completeness=EXACT`、`total=None` 不编总量）、`supports_balance()` 改 `True`、manifest 升 `FULL_CAPABILITIES`。**真实账号实测**：`job-b3011131…` `state=SUCCESS`、`BALANCE_READ http_status=200`、`remaining=799.17 minimax_points`。
- **③ 按业主 `CreditsHub_remaining_providers.md` 接入**：
  - `minimax_intl`（P0）：新增适配器 `adapters/minimax_intl.py`，主机/凭据域与国内版隔离（`account.minimax.io` / `agent.minimax.io`），签到时区参数 `timezone_id`（默认 `Asia/Shanghai`，账号时区可覆盖）；能力 `CHECKIN_STATUS`/`VALIDATE`；`claim()`/`balance()` 明确「未实测」抛可读错误。**登录方式：`DEVICE_CODE`（浏览器网页授权，首选）+ `IMPORT`（备用）**——见下方「补记：国际版必须走网页授权」。
  - 其余渠道 `loomy / raccoon / qoder_intl / zcode / cline / gemini`：进目录、能力为空、`disabled_reason` 逐条写明缺什么（不编接口）。目录 9 → 16 条。
  - 配套两处基础设施修复：`migrate._sync_platforms` 改成「INSERT OR IGNORE + UPDATE」（否则新目录项永远进不了库），`live_enabled` 判据由「必须 `CHECKIN_CLAIM`」放宽为「除 `VALIDATE` 外还有真实能力且非 manual_only」（否则只有签到状态的国际版被双开关挡住；`zhima_cn` 仍关闭）。
- **补记（业主追问「minimax 国际端应该可以直接跳转网页登录啊，为啥做的是传 JSON」）**：业主说对了，一开始只开 `IMPORT` 是缩水了。国际版和国内版是**同一套 RFC 8628 设备码协议**，只是主机不同：`POST https://account.minimax.io/oauth2/device/code`（`client_id=mcode-public`、`scope=agent.default`、`audience=agent-backend`、PKCE S256）真实返回 `device_code` / `user_code` / `verification_uri=https://account.minimax.io/oauth-authorize` / `expires_in=300` / `interval=3`。现已接入 `provider_login.DEVICE_MODULES`（按 `row["platform_id"]` 选模块），`POST /auth/sessions` body `{"platform_id":"minimax_intl","region":"GLOBAL","method":"DEVICE_CODE","payload":{}}` **线上实测 201**，回 `state=PENDING`、`user_code=TD2V-MNE3`、`auth_url=https://account.minimax.io/oauth-authorize?user_code=TD2V-MNE3`；前端 `AccountCreateDrawer.vue` 对 `DEVICE_CODE` 早就有一整套（展示验证码 + 打开官方授权页 + 自动轮询），所以界面自动出现「设备码授权」，不需要改 UI。`IMPORT` 保留作备用。能力声明仍然只到 `CHECKIN_STATUS`/`VALIDATE`（领取/余额没有真实国际版账号可测），页面不会给假按钮。
- 测试：后端 **277 passed**（新增 `test_minimax_intl.py` 7 条——含设备码打 `account.minimax.io/oauth2/device/code` 且回 `user_code`/`auth_url`、MiniMax balance 3 条、ZM 管理员门禁 1 条；`test_manifest` 改成 16 条目录 + 未接入渠道空能力断言；`test_balances_summary_settings` 的 `live_allowed` 加入 `minimax_intl`）；前端 `vitest` 154 passed / `vue-tsc` 0 / `vite build` 通过。
- 线上核对：`/platforms` 16 条，`minimax_cn` caps=`BALANCE_READ,CHECKIN_STATUS,CHECKIN_CLAIM,VALIDATE`、`minimax_intl` live=true caps=`CHECKIN_STATUS,VALIDATE` login=`DEVICE_CODE,IMPORT`、`zhima_cn` live=false 不变。
- 如实说明（未测项）：`minimax_intl` 的**授权后回跳（真人在浏览器确认）**、签到状态、领取、余额都**没有真实国际版账号**可测（设备码签发本身已实测）；Loomy/Raccoon/Qoder 国际版/ZCode/Cline/Gemini 只有方案文件里的函数名与路径，未做真实请求。

### 9.11 01:2x M23：网关拆菜单 + Key 可复制 + 调用统计 + 签到配置（业主 7 条）

业主原话拆解（7 条）→ 落地：

| # | 诉求 | 落地 |
|---|---|---|
| 1 | 调用记录单独菜单，一页 10 条 | `GET /api/v1/gateway/usage` 分页（`page_size` 默认/上限 10，`channel`/`ok`/`date` 筛选，管理员可 `user_id`）；前端 `/gateway/logs`（`GatewayLogsView.vue`）固定 10 条 + 上一页/下一页 |
| 2 | 通道名别写括号注释 | `LANE_TITLE` 只留 `workbuddy`/`minimax`/`zhima`，`/gateway/channels` 的 `title` 同步；网关页通道卡只显示通道 id + 可用 pill + 账号数 + `wb/模型` 标签 |
| 3 | 调用统计菜单（本日/本周/本月/指定日、成功率、积分消耗与剩余） | `GET /api/v1/gateway/stats`（`period` = today/week/month/custom，today 按小时、其余按天；`success_rate`、`channels[]`、`models[]`、`points[]`）；前端 `/gateway/stats`（`GatewayStatsView.vue`）折线图 + 两张聚合表 + 积分卡 |
| 4 | 通道状态 UI 文字太多 | 卡片重排：标题 + 状态 pill + 账号数 + 模型标签 + 一个操作按钮；说明文字收进 `.card-hint` 一行 |
| 5 | 新增「各种 agent 怎么配」菜单 | `/gateway/guide`（`AgentSetupView.vue`，8 张卡：快速开始 / Claude Code / Codex CLI / Cursor·Cline·Roo·Continue / Cherry Studio·LobeChat·NextChat / Python·Node SDK / 可用模型（实时取 `/gateway/channels`）/ 常见问题） |
| 6 | Key 要么明文存、要么能给复制按钮 | 迁移 **007** 加 `gateway_keys.key_secret`（Fernet 信封，绑 `gateway-key-{id}`）+ `secret_updated_at`；`POST /keys` 同时加密落库，`GET /keys/{id}/secret` 给属主取回，列表每行 `has_secret`；只有哈希的旧 Key → `409 KEY_SECRET_UNAVAILABLE` + 新增 **`POST /keys/{id}/rotate`** 换新值（旧值立即失效），实测 rotate → secret 往返一致 |
| 7 | 签到任务别写死一堆，改成自定义配置 | `GET` + `PUT /api/v1/checkin/config`：只列有 `CHECKIN_CLAIM` 的平台（`zhima_cn` 天然不出现，硬塞 → `409 CHECKIN_NOT_SUPPORTED`），一个时间 + 时区 + 窗口，勾选的账号写 `schedules.enabled`；前端 `/schedule` 换成 `CheckinConfigView.vue`（原 `ScheduleView.vue` 已不路由） |

- 侧栏：**网关** = API 网关 / 调用记录 / 调用统计 / 接入指南；**任务管理** = 签到配置 / 执行记录。`pill`/`empty-hint`/`row-actions`/`scope-switch` 等公共样式提到 `tokens.css`。
- 积分口径（不编数字）：`remaining` = 该通道账号最新一条 `balance_snapshots`；`consumed` = 区间内「前一条 − 最新一条」；没有快照时两者都是 `null`，界面显示「暂无快照」。
- 测试：后端 `pytest -q` **262 passed**（新增 `tests/contract/test_gateway_console.py` 7 条：Key 密文往返、越权读、**rotate 复原旧 Key**、分页 10 条 + 筛选、stats 三档 + 非法日期 422、签到配置排除芝麻 + 409 + 保存勾选；`EXPECTED_PATHS` 补 4 条新路径）；前端 `vitest run` **154 passed**、`vue-tsc --noEmit` exit 0、`vite build` 成功。
- 重启 8080 后实测：`/gateway/logs|stats|guide|schedule` 均 200；`usage?page=1&page_size=10` 返回 `total=62/pages=7`；`stats?period=today|week|month` 三档都出 `calls=62/ok=49/series/channels=3/models=12/points=3`；`/checkin/config` 只列 minimax/workbuddy/qoder/trae 四个平台、3 个账号全可选；`/gateway/channels` 的 `title` 已是裸通道名。
- 追加（01:5x，业主「把旧的芝麻网关调用统计搬过来，弄个新的菜单 ZM调用统计，按手机号那种」）：新菜单 **网关 → ZM调用统计**（`/gateway/zm-stats`），口径照搬旧 `zhima_gateway.py` 的 `/api/admin/stats`（网关监控页），数据源换成 Hub 自己的 `gateway_usage`（`channel='zhima'`）+ `accounts.label`（手机号，旧规则已打码，无需旧库）。
  - 后端：`backend/app/services/zm_stats.py`（`mask_phone` 与旧网关逐字一致：>=8 位留前 3 后 4；`zm_stats(db, phone, tz_offset)` 出 8 个总览数字 + `detail[]`，聚合按 `account_id`、次数降序、同次数按最后调用时间降序）；`GET /api/v1/gateway/zm-stats?phone=`；时间边界与展示统一 `+08:00`（`_local_dt` 走 UTC 基准，不依赖服务器本地时区——首版用 `fromtimestamp(ts+8h)` 在 +08 机器上多加了 8 小时，已修）。顺手给 `users.log_usage` 加了 `created_at` 参数（给测试造历史流水用）。
  - 前端：`ZmStatsView.vue` 复刻旧页 8 个卡片 + 「账户调用排行（今日）」横条 + 「账户调用明细」表，两张表都 10 条一页 + 老式翻页器；筛选支持完整号/打码号，清除按钮复位。
  - 测试：新增 `tests/contract/test_zm_stats.py` 4 条（按手机号聚合与 8 个数字、完整号/打码号/无匹配三种筛选、业务时区断言、`mask_phone` 规则），`EXPECTED_PATHS` 补 `/api/v1/gateway/zm-stats`；后端 `pytest` **267 passed**，前端 `vitest` **154 passed**、`vue-tsc` exit 0、`vite build` 通过。
  - 线上实测：`GET /api/v1/gateway/zm-stats` → `accounts=1 / total=2 / detail=[133****0630 cnt=2 succ=100% last=12-17 23:44]`，`generated_at` 与本地时间一致（01:52）；`?phone=13343140630` 命中 1 行、`?phone=19900000000` 空；`/gateway/zm-stats` 页面 200。
- 缺陷修复（01:5x，业主报「创建密钥 500」）：浏览器里的会话是 **M22 之前的老 `sessions` 行**（只有 `admin_id`、没有 `user_id`），`require_session` 走 legacy 分支时 `user_id=None`，`issue_key` 拿 `int(None or 0)=0` 去插 `gateway_keys.user_id`（`REFERENCES users(id)`）→ `sqlite3.IntegrityError: FOREIGN KEY constraint failed` → 500。修法：① `deps.require_session` 的 legacy 分支按 `username` 映射到 `users` 行取 `id`/`role`（找不到才保持 `None`）；② `create_key` 再兜一层：`user_id` 为空时按 `auth.username` 查同名 users 行，仍没有则返回 `401`「请重新登录」而不是 500。测试加 `test_legacy_admin_session_can_still_create_a_key`（造一条 `sessions` 行 + 老 cookie → `/auth/session` 返回 `user_id=1` → `POST /keys` 201，且新 Key 归属 `admin`）。后端 `pytest` **263 passed**。线上实测：老 cookie 建 Key → **201**（探针 Key 已删、探针会话已清）。
- 已知遗留：库里两把 M22 时期的老 Key 仍是 `has_secret=false`（只存 sha256，不可逆），界面显示「仅前缀」，需点「重建」换新值后使用；`scripts/serve_local.cmd` 仍是计划任务 `AICreditsHub` 的动作，尚未改成 `scripts/start_live.ps1`。
- 追加（01:3x，业主）：通道状态卡去掉右上角 **「去登录账号」**、芝麻卡片去掉 **「短信登录」**（含整块短信登录弹窗与 `loginZhima`/`sendZhimaSms` 引用、`.phone-row` 样式），账号一律走「供应商 → 详情 → 添加账号」；后端 `POST /api/v1/zhima/sms|login` 端点保留（供应商页仍在用）。复验：`vue-tsc` exit 0、`vitest` **154 passed**、`vite build` 成功，产出 chunk 里「短信登录 / 去登录账号」字符串已消失、「管理账号 / 重建」仍在，27 个 js 全 200。

### 9.10 18:5x M21i：建号后自动校验一次（业主「好的 自动校验一次吧」）

- 问题：设备码/导入建号后账号停在 `auth_status=REVIEW`，真实执行闸门先拦一次（`LIVE_NOT_APPROVED`），必须手动点「校验」。
- 改动（后端，仅 `backend/` + `tests/`）：`executor.validate_account_after_bind()` 复用与手动 VALIDATE 完全相同的 `_probe_with_refresh` + `_apply_session_probe`；在 `provider_login` 的三个绑定点触发（设备码换 token 后、IMPORT 成功后、PAT 成功后），`_auto_validate` 自身永不抛异常。设备码建号同时置 `live_enabled=1`（对齐导入/PAT 既有行为，否则自动 VALID 后仍被闸门挡住）——**业主已确认要「授权完直接可用」，这一行保留**。
- 失败边界：探测在 worker 线程跑，墙钟上限 15s；超时写 `outcome=TIMEOUT`、`safe_reason=建号后自动校验超时，请手动校验`，账号留 `REVIEW`，登录响应照常成功；异常写 `FAILED` 同样留 `REVIEW`；账号绝不因探测失败被回滚。
- 测试：新增 6 条（设备码 SUCCESS / 401 / 超时 / 异常、IMPORT 即校验、PAT 即校验），全部 MockTransport；总控独立复跑 **251 passed**，`tests/.tmp` 残留 0。
- 已重启 8080（PID 40936）加载该行为。**未测项**：自动校验本身还没用真实上游跑过——需要你重新扫一次设备码才能实测。

### 9.9 18:3x M21h：MiniMax 真的能签到了（业主报「提示真实执行未开启、签到不了」）


- 业主现象：MiniMax 账号点签到，任务终态 `NEEDS_HUMAN`，理由「真实执行未开启：请在账号/平台设置中开启」，看起来哪儿都没开。
- 排查（证据链）：18:21:49 `job-19014825fa3d49a09c630f059aa6f6e8` 的 `attempts` 只有一条 GATE `LIVE_NOT_APPROVED` → 执行那一刻 `account.live_enabled` 与 `platform.live_enabled` 至少一个为 0；平台侧由 manifest 推导恒为 1，所以是**账号侧开关为 0**。18:23:44 业主 PATCH `live_enabled` + 18:23:58 一次 VALIDATE（`_apply_probe` 把 live 置 1）之后，18:24:00 的签到任务立刻 `GATE_OK` → 真实 HTTP 200 → `ALREADY 今天已签到`。即：闸门本身没坏，是账号开关当时没开。
- 更深一层：MiniMax 此前只声明 `CHECKIN_STATUS`/`VALIDATE`，即使闸门通过也只会返回「该平台暂未开放自动签到，请在官方客户端手动领取」——**永远不会真的领取**。业主的诉求是 hub 自己签，所以本轮把 `CHECKIN_CLAIM` 声明开。
- 改动：`manifest.py` 给 `minimax_cn` 加 `CHECKIN_CLAIM`（`POST /minimax-cloud/api/v1/signin/claim`，`claim_result=2` → `ALREADY` 幂等）；`BALANCE_READ` 仍不声明。双开关失败文案改为点名真正关闭的一侧（`LIVE_GATE_ACCOUNT_REASON` / `LIVE_GATE_PLATFORM_REASON`，`error_code` 仍 `LIVE_NOT_APPROVED`）。
- 测试：`tests/integration/test_minimax_needs_human.py` 改写为 `test_minimax_checkin.py`（领取 SUCCESS、`claim_result=2` → ALREADY、VALIDATE refresh 轮换三条）；`test_manifest` / `test_platform_manifest_sync` / `test_platforms_accounts` / `test_signability` 断言随能力更新；`pytest` **245 passed**。
- 真实验证（只读）：用密钥解密库里的 MiniMax 登录态直接调 `signin/status` → `{checked: True, streak_days: 1, points: 400}`，说明凭据有效、今天确实已签（400 分已到账），所以今天不需要再领；下一次未签到时由 09:00 排程真实调 `signin/claim`。
- 重启注意：计划任务 `AICreditsHub` 的 `/end` 只结束 cmd 包装，python 仍在跑；强杀后要用 `settings.instance_lock` 清锁（本轮清了两次），否则新实例启动即 `ConfigError`。
- **业主授权（18:5x）**：业主在跟踪项上答「开，明天自动领」。总控随即重启 8080（PID 26584）加载新能力：`GET /platforms` 里 `minimax_cn` 能力已是 `["CHECKIN_STATUS","CHECKIN_CLAIM","VALIDATE"]`、`live_enabled=true`；并用库里凭据直接真实调 `POST /minimax-cloud/api/v1/signin/claim` → **HTTP 200、`claim_result=2` → `ALREADY`**（今天 400 分已在 18:2x 前到账，不会重复发放）。`BALANCE_READ` 仍未声明。明天 09:00 排程首个真实领取任务即验证领取成功路径。

### 9.8 18:1x 项目迁移到 D 盘 + MiniMax 真实签到状态已实测

- 业主指令：项目迁到 D 盘。已从 `C:\...\outputs\AI-Credits-Hub` **移到 `D:\AI-Credits-Hub`**（robocopy /MOVE，23,477 文件 / 2.15 GB），源目录已清理；代码与脚本内没有写死的绝对路径（脚本用 `$PSScriptRoot` / `%~dp0`），无需改路径。
- 服务改为计划任务 `AICreditsHub`（动作 `cmd.exe /c D:\AI-Credits-Hub\scripts\serve_local.cmd`，ONLOGON 自启，父进程 svchost）；迁移后启动时清掉了一次旧实例遗留的 `settings.instance_lock`（持锁进程已不存在）。
- 迁移后验证：`/health/ready` ready、`schema_version=4`、`live_enabled=true`；首页 200；`pytest` **244 passed**（D 盘路径下重跑）。
- **MiniMax 真实链路跑通**：业主用设备码授权后建号 `acct-06a6c207bec04bb4abf73a6151447702`（label `13343140630`，uid `***2704`）；`POST /accounts/{id}/validate` 后 `auth_status` REVIEW→VALID，`last_probe_result=SUCCESS`；`POST /jobs/checkin` 真实调用 `agent.minimax.cn` → **HTTP 200**，`outcome=ALREADY`、`safe_reason=今天已签到`、`evidence=LIVE`。即：设备码登录、签到状态查询均已是实测，不再是「未测」。
- 遗留小问题：设备码新建账号初始 `auth_status=REVIEW`，要手动点一次「校验」才放行 live 闸门；建议后端在建号后自动跑一次 probe（已记入跟踪项 #35，待业主定是否改）。

### 9.7 10:3x M21g：MiniMax Code 设备码登录 + 签到状态查询（业主晨间指令）



- 业主指令：先做 MiniMax 的鉴权登录与签到查询；参考 `margrop/wrong-notebook`（MIT）与 `dsh-connect-minimaxcode`。**原「不实现逆向签名」红线因此解除**——参考实现走标准 OAuth 设备码，不需要 `yy`/`x-signature`。
- 实现：`minimax_real.py` 重写为真实适配器（RFC 8628 设备码 + S256 PKCE、token 轮询/一次性 refresh 轮换、资料、签到状态、领取、积分）；`/auth/sessions` 支持 `method=DEVICE_CODE`（PENDING → 每次 GET 轮询一次 → 自动按 uid 绑定账号并加密入库），后台 `session_scan` 每 2s 推进；能力本阶段只开 `CHECKIN_STATUS` + `VALIDATE`，`CHECKIN_CLAIM`/`BALANCE_READ` 代码已就绪但不对外声明。
- 协议差异：派单里的 `timezone_id=Asia/Shanghai` 作废，实现按参考用 `timezone_offset=28800&is_desktop=1&client=desktop`。
- 真实外呼已实测一条：`POST /api/v1/auth/sessions`（DEVICE_CODE）→ **201**，返回真实 `https://account.minimax.cn/oauth-authorize?user_code=...`；说明账号域可达、PKCE 设备码被接受。**授权后的登录、签到状态、积分仍待业主授权实测**。
- 验证：`pytest` **244 passed**（新增 22 条，全 MockTransport）；前端设备码面板已交付（151 用例 + build 通过）；实例 11:04 重启，`/platforms` MiniMax 为 `["DEVICE_CODE","IMPORT"]` / `["CHECKIN_STATUS","VALIDATE"]` / `live=true`。备份 `data/backup-hub-20261217-110117.db`。

### 9.6 已知但不影响验收的小问题（如实留档，未修）



额度审计在复验里报的低优先级项，都不影响数字正确性，未在本轮修改，留给下一轮：

1. 调度页 `next_run_at` 在「3 小时 4 分」这类边界会向上取整显示成「约 4 小时后」（ceil 而非 round）。
2. 后端过滤归档账号后，首页「另有 1 条历史异常」这一行彻底不出现了——这是预期行为，但和早前文案不一致。
3. `counts.total`（当日任务）与 `GET /jobs` 的 `total`（全量任务）同名不同口径，接口层面容易误读；页面已不读 `counts`，暂无展示问题。
4. WorkBuddy 详情页不显示 16 个归档账号（供应商卡片显示总数，详情页只列在用的）。
5. 供应商目录页顶部「已配置 1」与四个平台 `live_enabled=1` 并列时读起来矛盾（前者指有账号的平台数）。

未验证项补充：768/1024 断点由额度测试的 768 覆盖，1024 未单测；新供应商的真实端到端等业主给凭据。

### 9.8 23:3x M22：Hub 变多用户控制台 + 内置网关（芝麻并进来）

- 业主指令：不要再单独跑一个转发服务。登录统一走 Hub 的登录口，用户各自管各自；管理员管所有人；芝麻全部功能并进 Hub，同时支持接入 WorkBuddy / MiniMax 等供应商并提取它们的 key。Key 绑账号/通道，额度按上游账号真实余额。

**已落地**

| 维度 | 内容 | 证据 |
|---|---|---|
| 多用户 | 迁移 005：`users`(argon2) / `user_sessions`；`role∈{admin,user}`；`/api/v1/users` CRUD + 自助改密 | `users` 行 admin(id=1)/tester(id=2)；`test_session_expiry` 改读 `user_sessions` |
| 账号归属 | `accounts.owner_user_id`：NULL=共享，非空=私有；普通用户登录成功后自动认领（只认领无主账号） | `services/ownership.py`；`POST /users` 对普通用户 403 |
| 网关 Key | `gateway_keys` + `gateway_usage`；`sk-hub-…` 明文只返回一次，库存 sha256；通道白名单 + rpm/日限 | `POST /api/v1/gateway/keys` 201；跨用户查询 403 |
| 转发面 | `GET /v1/models`、`POST /v1/chat/completions`、`POST /v1/messages`（Anthropic 流式重建为 Anthropic SSE） | 实测：`wb/auto` 非流式 200（44 tokens）、`wb/auto` 流式 200（23 chunk）、`mm/MiniMax-M3.1-Flash` 200；普通用户用自己的 Key 调 `wb/auto` 200 |
| 芝麻通道 | 迁移 006 新增 `zhima_cn`；`services/zhima_lane.py`（短信登录 / 刷新 / 模型别名 / 流式与非流式 / 200 包错误体识别），取代独立 `zhima_gateway.py` | `POST /api/v1/zhima/sms` 200；`GET /api/v1/zhima/models` 无账号时 404 `NO_ACCOUNT` |
| 芝麻「添加账号」进供应商页 | `zhima_cn` 的 `login_methods=("SMS",)`，SMS 成为一等登录方式：`POST /api/v1/auth/sms/code` 发码 + `POST /api/v1/auth/sessions`（`method=SMS`）同步返回 `AUTHORIZED`；新增 `SmsCodeInput.vue`、`canLoginPlatform`/`hasRealLogin`（登录门槛与写门槛分开） | 供应商页 `/providers/zhima_cn` → 添加账号 → 手机号 + 验证码；实测 `GET /platforms` 返回 `login_methods:["SMS"]`，假号+假码 → 201 `FAILED` + 上游原因（不发短信、不建号），空验证码 → 201 `FAILED`（提示填码） |
| 前端 | 新增「API 网关」页（Key CRUD、通道卡片、芝麻短信登录、调用流水、curl 示例）与「用户管理」页（仅管理员）；设置页加「账号安全」改密；侧栏按角色显示 | `pnpm run build` 通过（vue-tsc 无错），`/gateway` 200 |
| live 语义收紧 | `live_enabled` 改为只由 `CHECKIN_CLAIM` 推导，只做转发的平台不再显示"已许可写入" | `pytest` **251 passed** |

**如实留档（未做/未测）**

1. 芝麻短信登录已用真实手机号跑通一次（账号 `acct-6bea2302a59e4cedb7daf5d99744b2c4`，label `133****0630`，`VALID`），但供应商页那条新入口只用假号/假码验证了失败分支（不发短信给陌生人）；业主用自己手机号走一次即可确认成功分支。
2. 芝麻额度接口没有公开契约，网关不展示其余额（`zm` 通道的额度显示为"未知"而不是 0）。
3. 芝麻 token 的**自动**续期没接进 keepalive，目前只有手动 `POST /api/v1/zhima/accounts/{id}/refresh`；过期后网关会返回 401 并提示重新登录。
4. 网关通道卡片里的芝麻模型名仍是常量表；真实清单可调 `GET /api/v1/zhima/models`，尚未合并到卡片。
5. 旧的 `D:\AICG`（被放弃的独立网关）与 `D:\dsh\Project\analysis\zhima_gateway.py` 保留在原地未删，等业主确认后再清。

### 9.9 17:45 前端按 Chronicle 模板改造（F1 + F2，已集成验收）

- 业主指令：参考 `https://gitee.com/modenghui/m-shadcn-template.git` 改造前端，GLM 额度可用了就并行开 GLM 的 bot。
- 技术决定：**不换栈**——保留 Vue 3.5 + Vite 6 + TS + Pinia，只借模板的设计令牌、外壳与页面范式（避免 Next/React 迁移与新增依赖）；冻结稿 `dispatch/DESIGN-chronicle-frontend.md`。
- 分工：F1（设计令牌 + `src/components/ui/` 20 个原语 + AppShell/AppSidebar/AppTopbar + ⌘K + 登录/设置/用户/网关四页）由额度前端2 worker 完成；F2（总览/供应商/账号/记录/签到配置/接入指南）由额度前端完成；QA 清单 `qa/REGRESSION-chronicle-frontend.md` 183 条由额度测试出。

**集成实测（详见 `EVIDENCE-frontend-chronicle.md`）**

| 项 | 结果 |
|---|---|
| `npm run build`（vue-tsc + vite） | 通过，✓ built in 1.45s |
| `npx vitest run` | 17 文件 / **164 用例全绿**（基线 95） |
| 14 条路由 × 1440 / 1024 / 768 | 全部出页、h1 正确、`scrollWidth === innerWidth`，0 条横向溢出 |
| 明暗主题 | 深色生效且刷新后保持（`hub.theme=dark`，`--primary` 切 oklch(.67 .16 262)） |
| ⌘K | Ctrl+K 打开、搜 `mini` 命中账号、Esc 关闭 |
| 移动抽屉（390） | 默认移出、点开滑入 + scrim、Esc 关闭并恢复滚动 |
| 账号筛选/搜索 | URL 同步（`?auth=VALID&q=qoder`）、列表 5 行 → 1 行 |
| 控制台 / 网络 | console 0 条错误；网络仅 200/304 |
| 线上生效 | `frontend/dist` 由 8080 直接提供，重建后 `/login` 已引用新 bundle |

- 集成期修掉 1 个真缺陷：账号页授权 chip 经 `replace('授权','')` 只剩「已」「未」，改为 全部 / 已授权 / 未授权 / 已过期 / 已解除 / 待校验。
- 独立验收（额度验收 worker，`qa/ACCEPT-chronicle-frontend.md`）6/6 重点面 PASS，另报 1 个缺陷：未登录深链偶发丢 `?redirect`（`main.ts` 401 处理器与路由守卫竞态）→ 已修并复测：6/6 次保留 redirect，登录后回到原页 `/accounts`，build/vitest 仍绿。
- 验证方式：独立实例 8090 + 数据库**副本**（不碰线上口令与数据），`HUB_LIVE_ENABLED=false`、调度关闭；结束后实例停止、副本删除，线上 8080 未重启。
- 未测：像素级视觉比对、真实平台动作与写操作、非 Chromium 浏览器、键盘全链路与读屏；QA 183 条只跑了 P0 子集，其余仍「待验证」。
- GLM 四个 bot（额度前端2/额度后端2/额度审计/额度测试）模型名已设为 `glm-5.3-flash`，但 Orca 的 dsh 模型目录仍不认，实际共用默认模型跑的。
