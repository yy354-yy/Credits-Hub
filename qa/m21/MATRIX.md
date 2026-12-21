# M21 测试矩阵（新供应商与首页改版端到端回归）

- 维护：额度测试（QA）
- 建立：2026-12-17 04:1x（先建矩阵，后跑基线）
- 被测对象：本机 `http://127.0.0.1:8080`（运行中的真实实例，未重启；`live_enabled=true`）
- 契约依据：`CONTRACT.md` v3.0 + `dispatch/M21-provider-contract.md`（v3.1 增量）+ `docs/09.md`
- 写入边界：只写 `qa/**`；本矩阵与脚本位于 `qa/m21/`
- 状态口径：`PASS` 有实测输出；`FAIL` 实测不满足预期；`未测` 有明确原因（无凭据/无 Docker/未获写授权等），不估不算

## 0. 基线结论（2026-12-17 04:35）

- 后端 M21 增量（`login_methods`、TRAE/Qoder/MiniMax 登录会话）**尚未落到运行实例**：`GET /platforms` 无 `login_methods` 字段，三个新平台 `live_enabled=false`、`capabilities=[]`，`POST /auth/sessions` 仅支持 WorkBuddy（409 `CONTRACT_NOT_VERIFIED`）。这是当前 FAIL 的主因，等功能落地后复跑。
- 前端 M21（供应商目录/详情、登录方式驱动、首页口径模块）已构建进 `frontend/dist`，四尺寸渲染与首页数字复算通过。
- 基线实测：API 44 项（33 PASS / 11 FAIL）+ 浏览器 87 项（84 PASS / 3 FAIL）；明细见 `qa/m21/logs/api-m21.txt`、`cdp-m21.txt`。
- 复跑命令见 §7。

## 1. 登录（契约 §3、M21 §1–§3）

| ID | 需求来源 | 前置 | 步骤/命令 | 预期（契约级） | 证据路径 | 状态 | 备注 |
|---|---|---|---|---|---|---|---|
| M21-A01 | §3 | 未登录 | `GET /api/v1/summary` | 401 `AUTH_REQUIRED` | `logs/api-m21.txt` A01 | PASS | 实测 401 |
| M21-A02 | §3 | — | 错误密码 `POST /auth/login` | 401，统一提示，不区分用户名/密码 | A02 | PASS | 实际 message「用户名或密码错误」 |
| M21-A03 | §3 | — | 正确密码登录 | 200 + `csrf_token` | A03 | PASS | |
| M21-A04 | §3 | 已登录 | 检查 `Set-Cookie` | `hub_session` 含 HttpOnly、SameSite | A04 | PASS | 实际 `SameSite=strict`（大小写不敏感） |
| M21-A05 | §3 | 已登录 | 不带 `X-CSRF-Token` 发 POST | 403 `CSRF_INVALID` | A06 | PASS | |
| M21-A06 | M21 §2.4 | — | `POST /auth/sessions` WorkBuddy QR | 201 `PENDING` + https `auth_url` | L01 | PASS | 真实官方 state；未扫码 |
| M21-A07 | M21 §3 | 有 PENDING 会话 | `GET` 后 `DELETE` 会话 | 查询仍 PENDING；取消 204；取消后 CANCELED | L02–L04 | PASS | 取消后不建号 |
| M21-A08 | M21 §2.1 | 无 TRAE 凭据 | `POST /auth/sessions` TRAE `DEVICE_CODE` | 明确失败（409/422 或 201 FAILED），**不得假成功** | L05 | PASS | 实测 409 `CONTRACT_NOT_VERIFIED`「登录会话目前仅支持 WorkBuddy」 |
| M21-A09 | M21 §2.1 | 无 TRAE 凭据 | TRAE `IMPORT` + 非法 JSON | 201 `FAILED` + 人话 `safe_reason` | L06 | FAIL | 实测 409：后端未实现 IMPORT |
| M21-A10 | M21 §2.2 | 错误令牌 | Qoder `IMPORT`（令牌字符串） | 201 `FAILED` + 人话原因，不回显令牌 | L07 | FAIL | 实测 409：后端未实现 |
| M21-A11 | M21 §2.2 | 错误 PAT | Qoder `PAT` | 明确失败/不支持，不得假成功 | L08 | PASS | 实测 409（不支持），非假成功 |
| M21-A12 | M21 §2.3 | 非法输入 | MiniMax `IMPORT` 非法 JSON、缺必填 | 201 `FAILED` + 人话原因 | L09/L10 | FAIL | 实测 409：后端未实现 |
| M21-A13 | M21 §1 | — | 未接入平台 `POST /auth/sessions` | 409/422 明确拒绝 | L11 | PASS | 实测 409 |
| M21-A14 | M21 §2 | 已有 2 个真实账号 | 上述失败登录后核对账号数 | 账号列表不变 | L12 | PASS | 2 → 2 |
| M21-A15 | M21 §1 | — | `GET /api/v1/platforms` 字段 | WorkBuddy `login_methods=["QR"]`；三新平台 `["IMPORT"]`、`live_enabled=true`、`region=CN`；未接入 `capabilities=[]`、`login_methods=[]` | P02–P06 | FAIL | 字段缺失；qwen/codearts/doubao 仍 `MANUAL_ONLY` |
| M21-A16 | M21 §5 | 前端已登录 | 打开 WorkBuddy 详情 →「添加账号」 | 显示扫码登录入口；登录前不显示成功 | E2E-P02/P03/P04 | PASS | 抽屉打开，文案「扫码登录 / 创建并登录」 |
| M21-A17 | M21 §5 | 前端已登录 | 打开 TRAE/Qoder/MiniMax 详情 | 登录方式=「导入登录态」，可输入/上传 | E2E-P05-trae/qoder/minimax | FAIL | 实际「尚未接入」——后端未返回 `login_methods` 且 `live_enabled=false` |
| M21-A18 | M21 §5 | 前端已登录 | 打开未接入平台（千问） | 「添加账号」禁用，不发请求 | E2E-P06 | PASS | `disabled=true` |

## 2. 签到 / 余额（M21 §4）

| ID | 需求来源 | 前置 | 步骤/命令 | 预期 | 证据路径 | 状态 | 备注 |
|---|---|---|---|---|---|---|---|
| M21-B01 | §5.4 | 已登录 | `GET /api/v1/accounts` | 返回真实账号（YY-微信、19310270029） | B01 | PASS | 2 个，均 VALID |
| M21-B02 | §0 | 已登录 | `GET /api/v1/balances` | `remaining` 为十进制字符串或 null，不得用 0 冒充未知 | B02 | PASS | 2 条，无非法值 |
| M21-B03 | §5.7 | 当日已签到账号 | 连点 `POST /jobs/checkin` 两次 | 返回同一 `job_ids`，任务数不变 | J02 | PASS | `job-71c0…`/`job-53e7…` 两次一致，22→22（后 23→23） |
| M21-B04 | M21 §4 | 真实账号 | 点「签到」触发**新的**真实领取 | 成功/已领/无资格映射正确 | — | 未测 | 本机今日已签，重复点击走幂等；发起新的真实写操作需业主逐条同意（CONTRACT §0），本次不伪造 |
| M21-B05 | M21 §0 | 未接入平台账号 | 对未接入平台发起签到 | 422 `UNSUPPORTED_OPERATION` 或按钮禁用 | E2E-P06 | PASS | 无自动账号；UI 按钮禁用（API 422 无账号可测） |
| M21-B06 | §5.7 | 刚查询过余额 | 300s 内再次 `POST /jobs/balance` | 202 且 `cached` 非空（返回既有快照，不重复请求上游） | B06 | PASS | `202 cached=[{acct…, observed_at}]` |
| M21-B07 | M21 §4 | — | 校验 Qoder/TRAE/MiniMax 按能力返回 result | 有 `BALANCE_READ` 才回余额；无能力不回 | — | 未测 | 后端未接入，无账号/无 result 可断言 |

## 3. 首页总览（M21 首页改版）

| ID | 需求来源 | 前置 | 步骤/命令 | 预期 | 证据路径 | 状态 | 备注 |
|---|---|---|---|---|---|---|---|
| M21-C01 | 派单 §3 | 已登录 | 四尺寸打开 `/`、`/providers`、`/providers/workbuddy_cn`、`/accounts` | 可渲染、无文档级横向滚动 | E2E-V/R/T/B × 16 | PASS | 375/768/1280/1920；`scrollWidth==innerWidth` |
| M21-C02 | 派单 §3 | — | 375、1920 打开 `/login` | 无横向滚动、可登录 | E2E-V-375/1920-login | PASS | |
| M21-C03 | 派单 §3 | 已登录 | 首页「今日已签」vs `/accounts`+`/jobs` 复算 | 数值一致（`signed / total`） | E2E-O01 | PASS | 实测 `2 / 2` |
| M21-C04 | 派单 §3 | 已登录 | 首页「可领积分合计」按单位复算 | `4,400 WorkBuddy credits` 与 `/balances` 一致，不跨单位 | E2E-O03 | PASS | |
| M21-C05 | 派单 §3 | 已登录 | 首页「需处理异常」 | 只含现存账号可操作异常 | E2E-O02 | PASS | UI 计数 0（归档事件单独提示） |
| M21-C06 | §5.8 | 已登录 | `GET /summary` 口径 | `executed`=终态和、`pending`=进行中和、`by_state` 与 `/jobs` 一致 | S01–S04 | PASS | executed 17=SUCCESS 17 |
| M21-C07 | §5.8 | 已登录 | `platform_totals` vs 快照 | 启用量账号快照之和 | S05 | PASS | 4400 = 2100+2300 |
| M21-C08 | EVIDENCE-M21 §4.1 | 已登录 | `GET /summary.incidents` | 已归档账号旧事件不再作为可操作异常 | S06 | FAIL | 仍返回 `account_id=null, label="??-WorkBuddy-1"`；前端已用 label 过滤（C05 PASS），但接口口径未修 |
| M21-C09 | M21 §5 | 已登录 | 注入 `/summary` 500 | 显示「总览加载失败」错误态，不显示假余额/NaN | E2E-S02/S03 | PASS | CDP Fetch 注入，未改后端 |
| M21-C10 | M21 §5 | 已登录 | 注入空 summary/accounts/balances | 显示「还没有账号」空态，不显示假数字 | E2E-S04/S05 | PASS | |
| M21-C11 | M21 §5 | 已登录 | 将 `/summary` 延迟 3s | 显示骨架屏（无白屏） | E2E-S01 | PASS | skeletons=15 |
| M21-C12 | 派单 §3 | 已登录 | 全页文本扫描 | 无 `NaN`/`undefined`/白屏 | E2E-B × 16、O05 | PASS | |

## 4. 可靠性（派单 §4、EVIDENCE-M21 §1）

| ID | 需求来源 | 前置 | 步骤/命令 | 预期 | 证据路径 | 状态 | 备注 |
|---|---|---|---|---|---|---|---|
| M21-D01 | 派单 §4 | 有可查账号 | `POST /jobs/balance` → 轮询 `/jobs/{id}` | 创建到 RUNNING（或首次观察到终态）< 2s | J01 | PASS | 实测 84–107 ms，终态 SUCCESS；连续复跑会命中 300s 缓存，需等缓存过期或换账号 |
| M21-D02 | 派单 §4 | 当日有失败任务 | 遍历 `/jobs` 失败态 | 每条有 `error_code` 或 `result.safe_reason` | J03 | PASS | 当日 0 条失败样本，规则覆盖、无命中；样本不足见备注 |
| M21-D03 | 派单 §4 | 终态任务 | 间隔 0.4s 读两次 `/jobs/{id}` | 状态不变（刷新不丢状态） | J04 | PASS | SUCCESS/SUCCESS |
| M21-D04 | §0 | 失败任务 | 检查 `result.balance` | 失败任务不得带余额数字 | J05 | PASS | 0 条 |
| M21-D05 | 派单 §4 | 真实供应商 | 断网/401/429 重试与退避 | 有明确原因、不盲重试 | — | 未测 | 需要可控故障夹具与真实平台异常，本次未构造 |

## 5. 无 mock（派单 §5）

| ID | 需求来源 | 前置 | 步骤/命令 | 预期 | 证据路径 | 状态 | 备注 |
|---|---|---|---|---|---|---|---|
| M21-E01 | CONTRACT §0 | — | 静态检索 `backend/app`、`frontend/src`：`MOCK_FIXTURE|SIMULATION|seed-demo|mockAdapter|…` | 0 命中 | M01 | FAIL | 1 命中：`backend/app/migrations/001_init.sql:87` 的 `CHECK (mode IN ('SIMULATION','LIVE'))` 残留枚举（运行代码已只收 LIVE） |
| M21-E02 | CONTRACT §0 | — | 检查 `backend/app/adapters/mock.py` | 不存在 | M02 | PASS | |
| M21-E03 | CONTRACT §0 | — | 全仓检索明细（含 docs/tests/REPORT） | 只允许测试/文档提及 | M03 | PASS | 54 条历史文本命中，均在测试/文档/报告；应用代码仅 E01 那条 |
| M21-E04 | CONTRACT §0 | — | 失败任务/余额接口 | 任何失败不得显示编造余额（`null` 或实值） | B02、J05、E2E-S03/S05 | PASS | |

## 6. 未测清单（不估不算）

| 项 | 原因 | 解锁条件 |
|---|---|---|
| 三个新平台真实登录（TRAE 导入、Qoder 令牌、MiniMax 登录态） | 本机无三平台真实凭据；后端尚未实现 | 拿到合法凭据 + 后端落地 |
| TRAE/Qoder/MiniMax 真实签到与余额 | 同上，且真实写操作需业主逐条同意 | 凭据 + 明确写授权 |
| 新增的真实签到领取 | 今日已签；避免重复领取 | 次日或明确授权 |
| 401/429/断网退避（D05） | 无 synthetic 故障夹具、无可控断网 | 后端提供故障注入或代理断网 |
| Docker / 72h / HTTPS | 本机无 Docker（与 M0 一致） | 具备 Docker 的验收机 |
| 多浏览器（Firefox/WebKit） | 本机仅有 Chromium 1255（Playwright 缓存），qa 未装 npm 依赖 | 允许安装 Playwright 浏览器 |

## 7. 复跑命令（项目根）

```powershell
# 0) 前置：后端已在 127.0.0.1:8080 运行（本轮未重启）
# 1) 后端单测
cd backend; python -m pytest -q
# 2) 前端构建 + 单测
cd ../frontend; npm run build; npx vitest run
# 3) API 回归（写出 qa/m21/logs/api-m21.json）
cd ..; python qa/m21/api_m21.py --base http://127.0.0.1:8080 --out qa/m21/logs/api-m21.json
# 4) 浏览器四尺寸 + 状态注入（写 qa/m21/screenshots、logs）
node qa/m21/cdp_m21.mjs --base http://127.0.0.1:8080 --user admin --pass password123
# 只读基线（不建任务）：
python qa/m21/api_m21.py --skip-jobs
```

说明：`api_m21.py` 只触发**余额读取**与同日幂等的签到重复点击，不发起新的真实领取；`--skip-jobs` 可完全只读。
