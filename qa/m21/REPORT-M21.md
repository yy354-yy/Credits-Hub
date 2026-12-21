# M21f 回归与端到端测试报告（基线 + 复跑说明）

- 版本：基线 v1（功能落地后按 §7 复跑，更新本文件）
- 执行：额度测试（QA）｜2026-12-17 04:12–04:35（+08:00）
- 被测实例：`http://127.0.0.1:8080`（运行中的真实实例，**未重启**、未改库；`live_enabled=true`）
- 环境：Windows / Python 3.14.6 / Node 24；Chromium 159（Playwright `chromium-1255`，原生 CDP 驱动）
- 写入边界：只写 `qa/**`；本报告与矩阵在 `qa/m21/`
- 契约：`CONTRACT.md` v3.0 + `dispatch/M21-provider-contract.md`（v3.1）+ `docs/09.md`

## 1. 结论（先看这里）

| 层 | 结果 | 说明 |
|---|---|---|
| 后端单测 | **175 passed**（33.99s，exit 0） | 未覆盖 M21 新契约（后端 M21 未落地） |
| 前端构建 | **exit 0**（dist 已含 M21 页面） | `npm run build` |
| 前端单测 | **134 passed / 14 files**（555ms） | 含 `loginMethods.spec`、`loginPanels.spec`、`overviewMetrics.spec` |
| API 回归 | **33 PASS / 11 FAIL / 0 未测**（44 项） | 失败集中在后端未落地的 M21 增量 + 1 个历史口径 + 1 个迁移残留 |
| 浏览器 E2E | **84 PASS / 3 FAIL / 0 未测**（87 项） | 3 个失败均为三新平台登录入口（依赖后端） |

**判断：前端 M21（供应商目录/详情、登录方式驱动、首页口径复算、四尺寸、加载/空/错误态）基线可用；后端 M21 增量尚未生效，M21f 目前不能签收。** 三个新平台的真实登录/签到无法开始，WorkBuddy 之外的登录会话全部 409。功能落地后，直接复跑 §7 的 4 条命令即可（脚本会全量重算，无需改代码）。

## 2. 基线数据快照（04:35）

- 平台 8 个；`workbuddy_cn` 已接入（`BALANCE_READ/CHECKIN_STATUS/CHECKIN_CLAIM/VALIDATE`），真实账号 2 个：`19310270029`（2100）、`YY-微信账号`（2300）。
- `/summary`：`executed=17, success=17, pending=0`，`by_state={SUCCESS:17, CANCELLED:4}`，`platform_totals.workbuddy=4400`。
- `/jobs` 当日 24 条（含本轮新增余额读取），状态分布与 summary 一致。

## 3. API 回归（44 项，`qa/m21/logs/api-m21.txt`）

通过 33 项，覆盖：健康检查/OpenAPI、登录与 CSRF、Cookie 属性、WorkBuddy 扫码会话（创建/查询/取消）、TRAE DEVICE_CODE 明确拒绝、未接入平台拒绝、失败不建号、真实账号与余额格式、summary 四项加总自洽、`platform_totals=4400`、任务 93ms 起跑、连点幂等、失败无余额、缓存命中、无 mock 适配器。全部明细见日志。

失败 11 项（按根因分组）：

| 组 | 用例 | 期望 | 实际 | 根因 |
|---|---|---|---|---|
| 平台元数据 | P02 WorkBuddy | `login_methods=["QR"]` | 字段缺失 | 运行实例无 M21 字段 |
| | P03 trae_cn / P04 qoder_cn / P05 minimax_cn | `live_enabled=true`、`login_methods=["IMPORT"]`、`region=CN` | `live_enabled=false`、字段缺失、`caps=[]` | 后端 M21 未落地 |
| | P06 未接入平台 | `capabilities=[] && login_methods=[]` | `qwen_office`/`codearts_doer`/`doubao_work` 仍 `MANUAL_ONLY`，全缺 `login_methods` | 同上 |
| 新平台登录会话 | L06 TRAE 非法 JSON / L07 Qoder 错令牌 / L09 MiniMax 非法 JSON / L10 MiniMax 结构不合法 | `201 FAILED` + 人话 `safe_reason` | `409 CONTRACT_NOT_VERIFIED`「登录会话目前仅支持 WorkBuddy」 | 同上 |
| 历史口径 | S06 incidents | 只含现存账号，归档旧事件不上接口 | 仍返回 `{account_id:null, account_label:"??-WorkBuddy-1"}` | M21d 待修（前端已过滤，见 C05） |
| 无 mock | M01 静态检索 | `backend/app`、`frontend/src` 0 命中 | 1 命中：`migrations/001_init.sql:87 CHECK (mode IN ('SIMULATION','LIVE'))` | 迁移残留枚举，非运行路径；建议收尾清理 |

## 4. 浏览器 E2E（87 项，`qa/m21/logs/cdp-m21.txt`，25 张截图）

- 四尺寸 375/768/1280/1920 × 总览/供应商/供应商详情/账号管理 = 16 页：全部 `scrollWidth == innerWidth`，可渲染、无 `NaN/undefined`；截图 `m21-<尺寸>-<页面>.png`。
- 登录页 375/1920 无横向滚动并可完成登录（`m21-375-login.png`、`m21-1920-login.png`）。
- 首页数字复算（1280）：
  - 「今日已签」`2 / 2` = `/accounts`+`/jobs` 复算 → PASS（`E2E-O01`）
  - 「可领积分合计」`4,400 WorkBuddy credits` = 2100+2300 → PASS（`E2E-O03`）
  - 「需处理异常」`0`（归档事件单独提示，不计入）→ PASS（`E2E-O02`）
  - 业务日期 `2026-12-17 · Asia/Shanghai` 与 `/summary` 一致 → PASS（`E2E-O04`）
- 状态注入（CDP Fetch，未改后端）：加载态骨架 15 块（`m21-state-loading.png`）；`/summary` 500 → 「总览加载失败」且无假余额（`m21-state-error.png`）；空数据 → 「还没有账号」且无假数字（`m21-state-empty.png`）。
- 登录入口：
  - WorkBuddy 详情显示「扫码登录」，抽屉可打开、登录前无「已登录」成功 → PASS（`m21-drawer-workbuddy.png`）
  - 千问等未接入平台「添加账号」禁用（`title=该平台仅人工`）→ PASS
  - **TRAE / Qoder / MiniMax 详情显示「尚未接入」** → 3 个 FAIL（`m21-1280-trae/qoder/minimax.png`），原因同 P03–P05。
- 控制台：登录后零页面异常（登录前 `/auth/session` 401 属未登录探测，已排除；注入 500 错误已标注为测试预期）。

## 5. 最严重的 3 个失败（含复现）

### F1｜平台元数据缺 `login_methods`，阻断新供应商登录入口（P02–P06，UI 3 项）

- 影响：前端无法按契约渲染「扫码 / 导入登录态」；三新平台被当成「尚未接入」；未接入平台仍带 `MANUAL_ONLY`，与「未接入 → `capabilities=[]`」冲突。
- 复现（项目根，管理员登录后）：
```powershell
$c = New-TemporaryFile
curl.exe -s -c $c -X POST http://127.0.0.1:8080/api/v1/auth/login -H 'Content-Type: application/json' -d '{"username":"admin","password":"password123"}' | Out-Null
curl.exe -s -b $c http://127.0.0.1:8080/api/v1/platforms
```
- 实际：`items[*]` 无 `login_methods`；`trae_cn/qoder_cn/minimax_cn.live_enabled=false`；`qwen_office.capabilities=["MANUAL_ONLY"]`。
- 期望：`workbuddy_cn.login_methods=["QR"]`；三新平台 `live_enabled=true`、`login_methods=["IMPORT"]`、`region=CN`；未接入平台两个数组均为 `[]`。
- 证据：`qa/m21/logs/api-m21.txt` P02–P06；`qa/m21/screenshots/m21-1280-trae.png`。

### F2｜TRAE / Qoder / MiniMax 导入登录态未实现（L06/L07/L09/L10）

- 影响：三个新供应商无法通过 UI 或 API 建立登录态，M21 主需求无法验收。
- 复现：
```powershell
$csrf = (curl.exe -s -b $c http://127.0.0.1:8080/api/v1/auth/session | ConvertFrom-Json).csrf_token
curl.exe -s -b $c -X POST http://127.0.0.1:8080/api/v1/auth/sessions -H 'Content-Type: application/json' -H "X-CSRF-Token: $csrf" -d '{"platform_id":"trae_cn","region":"CN","method":"IMPORT","payload":{"auth_json":"this-is-not-json"}}'
```
- 实际：`409 {"code":"CONTRACT_NOT_VERIFIED","message":"登录会话目前仅支持 WorkBuddy"}`。
- 期望：`201 {"state":"FAILED","safe_reason":"…人话原因…","account":null}`，且不回显令牌；登录成功后 `account` 带 `VALID`。
- 证据：`qa/m21/logs/api-m21.txt` L06/L07/L09/L10。

### F3｜`/summary.incidents` 仍泄漏已归档账号事件（S06）

- 影响：接口口径不干净；首页目前靠 `splitIncidents` 用 label 兜底过滤（E2E-O02/C05 PASS），但其他消费者（通知、报表、后续页面）会拿到脏数据。
- 复现：`curl.exe -s -b $c http://127.0.0.1:8080/api/v1/summary` → `incidents[0] = {"account_id":null,"account_label":"??-WorkBuddy-1",...}`。
- 期望：只返回能关联到现存账号的事件；归档事件移到独立字段或不返回。
- 证据：`qa/m21/logs/api-m21.txt` S06；前端兜底见 `frontend/src/components/overview/overviewMetrics.ts::splitIncidents`。

> 次要但需收尾：M01（迁移 001 的 `'SIMULATION'` 残留枚举），不影响运行，建议随 M21 一并清理，避免静态审计反复报 FAIL。

## 6. 已验证的修复 / 回归点（对照 EVIDENCE-M21）

| 点 | 基线实测 | 用例 |
|---|---|---|
| 余额任务创建→终态延迟 | **93 ms**（另两轮 84/107 ms），终态 SUCCESS | J01 |
| 连点签到不重复建任务 | 两次返回同一 `job_ids`，任务数 22→22 / 24→24 | J02 |
| 首页口径 | 「今日已签」「可领积分」「需处理异常」与 `/accounts`+`/jobs`+`/balances` 复算一致 | E2E-O01–O05 |
| 扫码通道不假成功 | PENDING + 真实 `auth_url`；取消 204 → CANCELED；失败不建号 | L01–L04、L12 |
| 未接入平台不假成功 | TRAE DEVICE_CODE 409、千问按钮禁用 | L05、L11、E2E-P06 |
| 余额格式 | 全为十进制字符串/null，无编造 0 | B02、J05 |

**偶发风险（记录，不判 FAIL）**：中间轮次 WorkBuddy 建房返回过一次 `503 CONTRACT_NOT_VERIFIED「登录服务暂时不可用」`（trace `01MA08DAYT65G5KT5A94RTECHM`），下一轮首次尝试即成功。上游通道偶发 503 时前端应给可重试提示，建议 M21 收尾时确认重试体验。

## 7. 未测项（矩阵 §6，不估不算）

| 项 | 原因 |
|---|---|
| 三新平台真实登录/签到/余额 | 本机无三平台凭据，且后端未实现 IMPORT |
| 新的真实签到领取 | 今日两账号已签，重复点击走幂等；真实写操作需业主逐条同意（CONTRACT §0） |
| 401/429/断网退避 | 无可控故障夹具与代理断网，不构造假结果 |
| 未接入平台签到 422 | 无自动账号，仅验证了 UI 禁用 |
| Docker / 72h / HTTPS | 本机无 Docker（与 M0 一致） |
| Firefox/WebKit | 本机仅 Chromium 1255；`qa/` 未装 npm 依赖 |

## 8. 证据索引

| 路径 | 内容 |
|---|---|
| `qa/m21/MATRIX.md` | 测试矩阵（需求来源/前置/步骤/预期/证据/状态） |
| `qa/m21/api_m21.py` | API 回归脚本（`--skip-jobs` 可只读） |
| `qa/m21/cdp_m21.mjs` | 四尺寸 + 状态注入 + 登录入口 E2E（原生 CDP，无 npm 依赖） |
| `qa/m21/logs/api-m21.{txt,json}` | 44 项逐条结果 |
| `qa/m21/logs/cdp-m21.{txt,json}` | 87 项逐条结果 + 控制台 |
| `qa/m21/logs/backend-pytest-baseline.txt` | 175 passed |
| `qa/m21/logs/frontend-build-baseline.txt` | 构建 exit 0 |
| `qa/m21/logs/frontend-vitest-baseline.txt` | 134 passed / 14 files |
| `qa/m21/screenshots/*.png` | 25 张：4 尺寸 × 4 页、登录页 2、3 个状态、WorkBuddy 抽屉、三新平台详情 |

## 9. 复跑命令（项目根，功能落地后）

```powershell
cd backend; python -m pytest -q
cd ..\frontend; npm run build; npx vitest run
cd ..; python qa/m21/api_m21.py --base http://127.0.0.1:8080 --out qa/m21/logs/api-m21.json
node qa/m21/cdp_m21.mjs --base http://127.0.0.1:8080 --user admin --pass password123
```

注意：`api_m21.py` 默认会读余额并做同日幂等签到重复点击（不发新领取）；连续复跑时余额 300s 缓存会让 J01 变「未测」，等缓存过期或换账号即可；只想只读请加 `--skip-jobs`。
