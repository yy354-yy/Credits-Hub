# M21f 复跑报告（新代码 · schema 4 · 2026-12-17）

- 被测实例：`http://127.0.0.1:8080`，`/health/ready` → `{"status":"ready","schema_version":4,"live_enabled":true}`
- 后端进程 PID 28892，启动时间 **05:12:28**（复跑期间 8080 于 05:12 重启过一次，见 §5）
- 本轮窗口：04:57（套件）→ 05:14（浏览器/接口终态快照），全部时间 UTC+8
- 只写 `qa/m21/`；未改 `backend/`、`frontend/`、`tests/`，未重启 8080，未新建/修改账号与平台配置
- 上一版 `REPORT-M21.md`（04:35 基线）保留不动，本报告以 05:12:28 之后实例为准

## 0. 总结（先看这里）

| # | 总控要求 | 结果 | 数字 | 证据 |
|---|---|---|---|---|
| 1 | `cd backend && python -m pytest -q` | **PASS** | 212 passed，42.56s | `logs/pytest-m21f.txt`（04:57:49） |
| 2 | `npx vitest run` + `npm run build` | **PASS** | vitest 151 passed / 15 files（677ms）；build exit 0（983ms） | `logs/vitest-m21f.txt`、`logs/build-m21f.txt`（04:57） |
| 3 | `smoke_m21.py`、`--probe-imports` | **PASS（有覆盖缺口）** | 重启前 23/23、30/30；重启后 20/20、27/27 | `logs/smoke-m21f.txt`、`logs/smoke-imports-m21f.txt`、`logs/smoke-*-post-restart.txt`（05:16） |
| 4 | 375/768/1440 × 6 页 + Tab/Enter/Esc + 无横向溢出 | **FAIL（部分）** | 100 项：93 PASS / 7 FAIL / 0 未测 | `logs/cdp-m21f-r1.{json,txt}`（05:14:06） |
| 5 | 新供应商 UI（MiniMax 仅查询；Qoder/TRAE 已接入 + 导入/PAT） | **FAIL** | 9 项：2 PASS / 7 FAIL | 同上 + `screenshots/m21f-1440-{minimax,qoder,trae}.png` |
| 6 | 接口契约回归（44 项） | **FAIL（部分）** | 44 项：39 PASS / 5 FAIL / 0 未测 | `logs/api-m21f-r1.{json,txt}`（05:14:49） |

合计：**PASS 132 / FAIL 12 / 未测 0**（浏览器 100 + 接口 44 = 144 项检查；12 个 FAIL 归并为 3 个问题，见 §3）。

最坏的 3 个问题：

1. **05:12 重启把三个新平台的 `live_enabled` 重置为 false**，供应商页由「已接入」变「尚未接入」，详情页「登录方式」变成「尚未接入」、「添加账号」被禁用 —— 直接压掉要求 5 的 10 项检查（UI 7 + 接口 3）。
2. `capabilities=['MANUAL_ONLY']` 出现在 3 个未接入平台（qwen_office / codearts_doer / doubao_work），与 `dispatch/M21-provider-contract.md` §1「未接入平台 `capabilities=[]`」不符。
3. `backend/app/migrations/001_init.sql:87` 仍保留 `CHECK (mode IN ('SIMULATION','LIVE'))`（运行代码已拒绝 SIMULATION，属迁移文本残留）。

## 1. 套件（要求 1–2）

| 命令 | 结果 | 耗时 | 证据 |
|---|---|---|---|
| `cd backend; python -m pytest -q` | **212 passed, 0 failed** | 42.56s | `qa/m21/logs/pytest-m21f.txt` |
| `cd frontend; npx vitest run` | **151 passed / 15 files** | 677ms | `qa/m21/logs/vitest-m21f.txt` |
| `cd frontend; npm run build` | **exit 0**，`✓ built in 983ms` | — | `qa/m21/logs/build-m21f.txt` |

与总控给的基线一致（212 / 151 / build 0）。

## 2. 冒烟（要求 3）

- 04:57（重启前）：`smoke_m21.py` **23 passed, 0 failed**；`--probe-imports` **30 passed, 0 failed**。
- 05:16（重启后，同一实例终态）：**20 passed, 0 failed**；`--probe-imports` **27 passed, 0 failed**。
- **缺口（必须指出）**：重启后少掉的 3 条是 `platform.trae_cn.capabilities`、`platform.qoder_cn.capabilities`、`platform.minimax_cn.capabilities`。`scripts/smoke_m21.py:116` 只在 `live_enabled` 为真时才断言 `capabilities`，平台被降级后这些断言**静默消失**，所以冒烟 20/20「全绿」并不能证明「已接入」。这正是本次 §3 问题 1 没被冒烟发现的原因。

## 3. FAIL 清单（不修饰）

### 问题 1（阻断要求 5）：重启后三个新平台被降级为未接入

- 现象（05:13–05:14 快照）：
  - `/providers` 卡片：MiniMax / Trae / Qoder 均显示 **「尚未接入」**，签到列显示「—」；要求是 MiniMax「仅查询」、Trae/Qoder「已接入」。
  - `/providers/minimax_cn`、`/providers/trae_cn`、`/providers/qoder_cn` 详情页「登录方式 **尚未接入**」，「添加账号」**disabled**；要求是「导入登录态」/「访问令牌（PAT）」入口可用。
  - `GET /platforms`：`minimax_cn`、`trae_cn`、`qoder_cn` 的 `live_enabled=false`（`login_methods` 仍在：IMPORT / IMPORT / PAT+IMPORT）。
- 时间线证据：
  - 05:00、05:09 两个时间点读 `/platforms`，三者 `live_enabled=true`（当时 UI 为「已接入」「仅查询」，详情页登录方式正确）。
  - 05:12:28 后端重启（PID 28892）。
  - 05:13 `/platforms` 三者变 `live_enabled=false`。
- 根因（代码定位，未改代码）：`backend/app/db/migrate.py:54` 启动时 `UPDATE platforms SET ... live_enabled=?`，写死 `1 if platform_id == 'workbuddy_cn' else 0`，注释为「controller ruling … stay 0 until a real credential is verified」。即**每次启动都会把 Qoder/TRAE/MiniMax 的 live 开关复位为 0**，与本次验收期望（显示已接入、可导入/PAT）冲突。需要总控确认：是改验收口径，还是改 `migrate.py`/`manifest.py` 的启动覆盖逻辑并在重启后重新置位。
- 影响：要求 5 的 UI 断言 7 条（P01–P05、P07、P08）+ 接口断言 3 条（P03–P05）全部 FAIL。
- 复现：
  - `python qa/m21/api_m21.py --base http://127.0.0.1:8080` → 看 `P03/P04/P05`
  - `node qa/m21/cdp_m21f.mjs` → 看 `M21F-P01..P08`

### 问题 2（低）：未接入平台 `capabilities` 不是 `[]`

- `GET /platforms` 返回：
  - `qwen_office: caps=['MANUAL_ONLY'] methods=[]`
  - `codearts_doer: caps=['MANUAL_ONLY'] methods=[]`
  - `doubao_work: caps=['MANUAL_ONLY'] methods=[]`
- `dispatch/M21-provider-contract.md` 第 28 行：「未接入平台：`live_enabled=false`、`capabilities=[]`、`login_methods=[]`」。`login_methods` 已正确为 `[]`，`capabilities` 不符。
- 影响：UI 侧已正确显示「尚未接入」且按钮禁用（`M21F-P09` PASS，title=「该平台仅人工，系统不创建自动账号」），所以是接口字面与语义的偏差。若 `MANUAL_ONLY` 是产品定义的独立类别（「仅人工」≠「未接入」），请同步契约；否则应返回 `[]`。
- 证据：`logs/api-m21f-r1.txt` 的 `FAIL P06`。

### 问题 3（低）：迁移脚本残留 SIMULATION

- `backend/app/migrations/001_init.sql:87`：`mode TEXT NOT NULL CHECK (mode IN ('SIMULATION', 'LIVE'))`。
- 运行时代码已拒绝仿真（冒烟 `security.*`/`jobs.*` 相关检查与 `tests/` 均通过），属旧迁移文本未清理；`backend/app` 内仅此 1 处命中（非应用代码 54 处不计）。
- 证据：`logs/api-m21f-r1.txt` 的 `FAIL M01`。

## 4. 响应式 / 键盘（要求 4）

- 视口 375 / 768 / 1440 × 页面 总览 `/`、供应商 `/providers`、账号 `/accounts`、签到任务 `/schedule`、执行记录 `/runs`（`/records` 是重定向到 `/runs`，已按 `/runs` 验证）、设置 `/settings`。
- 18 个页面全部 **无横向溢出**（`scrollWidth == innerWidth`，另列了越界元素，均为 0）。
- 18 个页面全部可渲染、含预期标题、无 `NaN/undefined`。
- 首页口径复算（`/summary`+`/accounts`+`/platforms`+`/balances`+`/jobs`）：今日已签、需处理异常、可领积分合计（按单位）、业务日期一致，**5/5 PASS**。
- 键盘：Tab 14 次命中 13 个不同交互元素（含侧栏、刷新、主题切换、筛选框、下拉），13/13 有可见焦点样式；**Enter** 可激活「添加账号」打开抽屉；**Esc** 可关闭抽屉。均 PASS。
- 状态：加载骨架屏（15 个 skeleton）、总览 500 错误态（「总览加载失败/重试」）、无账号空态（「还没有账号」）均 PASS，且无假数字。
- 登录页 375/1440 无横向溢出，管理员登录 PASS。
- 截图 28 张：`qa/m21/screenshots/m21f-{375,768,1440}-<page>.png`、`m21f-{375,1440}-login.png`、`m21f-state-{loading,error,empty}.png`、`m21f-1440-{minimax,qoder,trae,focus}.png`、`m21f-1440-drawer.png`（抽屉截图为 05:02 键盘专项留存）。

## 5. 未测项与说明

1. **MiniMax 行内「签到」按钮**：当前无 MiniMax 账号（实例只有 2 个 WorkBuddy 账号），且本轮不创建账号/不写库。已从页面级验证：MiniMax 详情页无任何「签到」按钮（`M21F-P06` count=0），卡片签到列为「仅查询」/「—」。行内按钮本身**未测**，等有真实 MiniMax 账号再补。
2. **三个新平台的真实登录/签到**：无 PAT/登录态凭据，且需要业主授权，未执行（`POST /auth/sessions` 仅覆盖结构校验分支）。
3. **真实签到写操作**：沿用契约 §0，只做了同日幂等/只读校验（`J01` 余额读、`J02` 连点不重复建任务），未发起新的真实签到。
4. `/records`：路由重定向到 `/runs`，按 `/runs` 验证；重定向本身未单独断言（1 条，可忽略）。

## 6. 证据索引

| 文件 | 内容 | 时间 |
|---|---|---|
| `qa/m21/logs/pytest-m21f.txt` | 212 passed | 04:57:49 |
| `qa/m21/logs/vitest-m21f.txt` | 151 passed / 15 files | 04:57:08 |
| `qa/m21/logs/build-m21f.txt` | build exit 0 | 04:57:10 |
| `qa/m21/logs/smoke-m21f.txt` | 23/23（重启前） | 04:57:06 |
| `qa/m21/logs/smoke-imports-m21f.txt` | 30/30（重启前） | 04:57:07 |
| `qa/m21/logs/smoke-m21f-post-restart.txt` | 20/20（重启后，少 3 条 capabilities） | 05:16 |
| `qa/m21/logs/smoke-imports-m21f-post-restart.txt` | 27/27 | 05:16 |
| `qa/m21/logs/api-m21f-r1.txt` / `-r1.json` | 44 项：39/5/0（05:14 快照） | 05:14:49 |
| `qa/m21/logs/cdp-m21f-r1.txt` / `-r1.json` | 100 项：93/7/0（05:14 快照） | 05:14:06 |
| `qa/m21/logs/cdp-m21f-console-r1.txt` | E2E 控制台原文（05:14） | 05:14 |
| `qa/m21/logs/cdp-keys.txt` | 键盘专项（Tab/Enter/Esc）5/5 | 05:02 |
| `qa/m21/screenshots/m21f-*.png` | 28 张 | 05:13–05:14 |

## 7. 复跑命令（项目根，PowerShell）

```powershell
cd backend; python -m pytest -q
cd ..\frontend; npx vitest run; npm run build
cd ..
python scripts/smoke_m21.py
python scripts/smoke_m21.py --probe-imports
python qa/m21/api_m21.py --base http://127.0.0.1:8080 --out qa/m21/logs/api-m21f.json
node qa/m21/cdp_m21f.mjs --base http://127.0.0.1:8080
node qa/m21/cdp_keys.mjs --base http://127.0.0.1:8080
```

## 8. 与 04:35 基线相比

- 已修复：`login_methods` 缺失、IMPORT 失败会话返回 201 FAILED、归档账号旧事件上首页、`S04` 口径（summary 只统计现存账号，已在脚本按现存账号过滤）。
- 新出现：重启后 `live_enabled` 复位（本报告问题 1）。
- 仍存在：`MANUAL_ONLY` 与契约字面不符（问题 2）、迁移残留 SIMULATION（问题 3）。

## 9. 复跑（05:29，新实例 PID 32604，05:25:05 启动）

总控修复后**全量重测**（不是只跑差异项）。实例：`/health/ready` → `schema_version=4`、心跳 21:27:06Z；`/platforms` 实测：workbuddy/qoder/trae/minimax 均 `live_enabled=true`、`evidence=LIVE`；lobsterai `evidence=NOT_INTEGRATED`、`caps=[]`；qwen_office/codearts_doer/doubao_work `evidence=MANUAL_ONLY`、`manual_only=true`、`caps=["MANUAL_ONLY"]`、`live=false`。

### 9.1 终态计数

| 项 | 结果 | 证据（本轮） |
|---|---|---|
| 接口契约 44 项 | **44 PASS / 0 FAIL / 0 未测** | `qa/m21/logs/api-m21f.{json,txt}`（05:28） |
| 浏览器 100 项（375/768/1440 × 6 页 + 键盘 + 状态 + 供应商） | **100 PASS / 0 FAIL / 0 未测** | `qa/m21/logs/cdp-m21f-console.txt`（05:29:16，100/0；同名 JSON 已被 05:56 轮覆盖），截图 `m21f-*`（05:29） |
| 冒烟 | **23 passed / 0 failed**；`--probe-imports` **30 / 0** | `qa/m21/logs/smoke-m21f-r2.txt`、`smoke-imports-m21f-r2.txt`（05:29） |
| 后端单测 | **222 passed**（40.93s） | `qa/m21/logs/pytest-m21f-r2.txt`（05:30:29） |

合计：**144 项检查 → 144 PASS / 0 FAIL / 0 未测**（接口 44 + 浏览器 100）。

### 9.2 逐条核对修复

- **问题 1（重启降级）**：已消失。四平台 `live_enabled=true`；供应商卡片 MiniMax「已接入 + 仅查询」、Trae/Qoder「已接入」；详情页 MiniMax/TRAE「导入登录态」、Qoder「访问令牌（PAT）/ 导入登录态」，「添加账号」enabled。`M21F-P01..P09` 全 PASS。启动稳定性由总控在 05:26 重启中验证，本轮验证的是该进程当前状态。
- **问题 2（MANUAL_ONLY）**：按总控 05:26 补写的契约口径改断言：人工记账平台 `manual_only=true`、`caps=["MANUAL_ONLY"]`、`methods=[]`、live=false；未接入平台 `caps=[]`、`methods=[]`、`evidence=NOT_INTEGRATED`。`P06` PASS。`qa/m21/api_m21.py` 的 P06 已更新；本报告 §3 问题 2 的旧结论按新契约作废（原文保留以留痕）。
- **问题 3（001_init.sql 残留）**：已清理，`M01` PASS（`backend/app` 0 命中）。
- **冒烟盲区**：`scripts/smoke_m21.py` 已改为无条件断言 capabilities；本轮 23/23 的输出中重新包含 `platform.trae_cn.capabilities`、`platform.qoder_cn.capabilities`、`platform.minimax_cn.capabilities`，降级会显式 FAIL 而不再静默。

### 9.3 仍未测（只有这些）

1. **三个新平台的真实登录与外呼**（MiniMax / TRAE / Qoder）：没有真实凭据、未获授权，`POST /auth/sessions` 只覆盖结构校验分支；真实导入/PAT 登录与真实余额/签到外呼**未测**。
2. **MiniMax 行内「签到」按钮**：实例仍无 MiniMax 账号，本轮不建账号、不写库；只做了页面级验证（详情页无「签到」按钮、卡片签到列「仅查询」）。行内按钮本身**未测**。
3. **再次重启后的 live 稳定性**：本轮不重启 8080（避免打断总控），只验证当前进程；若需 QA 复核「重启后仍为 true」，需授权重启一次。

### 9.4 本轮命令

```powershell
cd backend; python -m pytest -q                      # 222 passed
python scripts/smoke_m21.py                          # 23 passed
python scripts/smoke_m21.py --probe-imports          # 30 passed
python qa/m21/api_m21.py --base http://127.0.0.1:8080 --out qa/m21/logs/api-m21f.json   # 44/44
node qa/m21/cdp_m21f.mjs --base http://127.0.0.1:8080                                   # 100/100
```

## 10. 前端文案与回退改动后复跑（05:56，dist `index-CYyR3HEO.js`）

背景：前端于 **05:40:54** 重新构建，线上 `index-CYyR3HEO.js`（138,426 B，dist mtime 05:40:54，已确认服务端返回该文件名）；`summary.checkin` / `summary.accounts` 的兼容回退代码已删除。前端用例 **151→149**（删除 2 条随回退代码废弃的用例）。本轮新增 8 项断言（卡片文案区分、首页字段口径、字段缺失回退），浏览器总数 100→**108**。

### 10.1 计数

| 项 | 结果 | 证据（本轮） |
|---|---|---|
| 浏览器 108 项（原 100 + 新增 8） | **108 PASS / 0 FAIL / 0 未测** | `qa/m21/logs/cdp-m21f-r3.{json,txt}`、`cdp-m21f-r3-console.txt`（05:56:52） |
| 前端单测 | **149 passed / 15 files**（563ms） | `qa/m21/logs/vitest-m21f-r3.txt`（05:55:57），与总控说明一致，非回归 |
| 实例 | 仍是 PID 32604（05:25:05 启动，未重启）；`/health/ready` 正常 | — |

### 10.2 新增 8 项结果

- `M21F-P10` **PASS**：供应商目录卡片 千问办公（人工）/ CodeArts Doer（人工）/ 豆包工作（人工）**3/3 显示「仅人工记账」**，且三者文本均**不含**「尚未接入」。
- `M21F-P11` **PASS**：LobsterAI 卡片仍显示「尚未接入」（文本：`LobsterAI | 国内版 · LobsterAI credits | 尚未接入 | 绑定账号 0 | 签到 — | 尚未绑定账号`），**不含**「仅人工记账」。
- `M21F-P12` **PASS**：千问详情页仍为「尚未接入」，且「添加账号」`disabled=true`（详情页保留原口径，与卡片区分）。
- `M21F-O06` **PASS**：`/summary` 含稳定字段 `checkin{expected,signed,checked,need_login}` 与 `accounts{total,archived,disabled,enabled}`（实测 expected=2、signed=2、checked=2；total=2、archived=16、disabled=0）。
- `M21F-O07` **PASS**：首页「今日已签」显示 **2 / 2**，与 `summary.checkin.signed/expected` 完全一致；副标题与差值一致（「今天都签完了」），无本地估算。
- `M21F-O08` **PASS**：首页账号计数子行 = **「共 2 个账号（另有 16 个归档）」**，与 `summary.accounts.total/archived` 一致。
- `M21F-O09` **PASS**：checkin 有值时首页无空白、无 `0 / 0`、无 `—`。
- `M21F-O10` **PASS**：注入缺少 `checkin`/`accounts` 字段的 summary 后，首页「今日已签」显示 **「—」** 且无账号子行（`{"value":"—","text":"今日已签 —"}`），确认不再本地估算；截图 `qa/m21/screenshots/m21f-state-no-checkin.png`。

原有 100 项（375/768/1440 × 6 页无横向溢出、Tab/Enter/Esc、加载/错误/空态、MiniMax「仅查询」、Trae/Qoder「已接入」+ 导入/PAT 入口、未接入按钮禁用、首页/供应商数字口径）**全部 PASS**，无回归。

### 10.3 仍未测（与 §9.3 相同）

1. 三个新平台（MiniMax / TRAE / Qoder）的真实登录与外呼：无真实凭据、未授权。
2. MiniMax 行内「签到」按钮：实例仍无 MiniMax 账号，本轮未建账号、未写库；仅页面级验证。
3. 再次重启后的 `live_enabled` 稳定性：本轮未重启 8080。

### 10.4 复跑命令

```powershell
cd frontend; npx vitest run                      # 149 passed / 15 files
node qa/m21/cdp_m21f.mjs --base http://127.0.0.1:8080   # 108/108
```
