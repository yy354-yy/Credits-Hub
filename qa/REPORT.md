# 阶段 C 验收报告（第 2 轮回归）

- 日期：2026-12-16
- 验收：额度验收（qa）
- 本轮范围：对第 1 轮 F1（T24 移动端 390 横向溢出）、F2（A04 回调路径偏差）修复后的回归 + 全量冒烟 + 基线复跑；未改 backend/frontend/docs/deploy/CONTRACT
- 被测基线：backend **67 passed**（`qa/logs/backend-pytest-round2.txt`）、frontend build 成功 + Vitest **44 passed**（`qa/logs/frontend-vitest-round2.txt`、`frontend-build-round2.txt`）
- 环境：Windows 本机；新独立库 `qa/tmp/qa-run2/hub.db` + `qa/tmp/qa-run2/hub.key`；服务 `127.0.0.1:8081`（network_guard 包装）
- 边界：只写 `qa/`；未访问真实平台、未部署、未推送

## 0. 第 2 轮结论（先看这里）

| 状态 | 第 1 轮 | 第 2 轮 | 变化 |
|---|---:|---:|---:|
| PASS | 43 | **45** | +2 |
| FAIL | 2 | **0** | −2 |
| 未测 | 23 | **23** | 0 |
| 阻塞 | 0 | 0 | 0 |
| 合计 | 68 | 68 | — |

- **F1 已修复并通过回归**：390 宽 `/accounts` 文档级 `scrollWidth` 437 → **380**（视口 390），`bodyScrollWidth=380`；四尺寸六页 E2E **80/80 PASS**（第 1 轮 79/80）。
- **F2 已修复并通过回归**：契约路径 `GET /api/v1/authorization/callback` → **409 AUTH_MODE_UNSUPPORTED**（符合 CONTRACT §5.3）；旧实现路径 `/api/v1/accounts/authorization/callback` 已移除 → **404 NOT_FOUND**；OpenAPI 仍 24 paths，后端测试由 66 增至 **67 passed**。
- **全量冒烟**：19/19 PASS（`qa/logs/smoke-round2-8081.txt`）。
- **API 边界回归**：8/8 PASS，结论 PASS（`qa/logs/api-edge-checks-round2.txt`）。
- **修复范围**（仅 2 处，未扩散）：前端 `frontend/src/styles/tokens.css`（`.switch{position:relative}`、`.switch input{clip-path:inset(50%)}`）；后端 `backend/app/api/accounts.py`（回调路由挂到 `/api/v1/authorization/callback`）。
- **未测仍为 23 条**：原因与本轮修复无关（缺 synthetic 故障夹具、无 3 天/72h、无 Docker/HTTPS、N01–N08 本机不可验证），见 §4。

第 1 轮记录保留如下（§1–§7 为第 1 轮原文，FAIL 条目已加回归结论）。

## 1. 计数（68 条矩阵，第 1 轮）

| 状态 | 数量 | 占比 |
|---|---:|---:|
| PASS | 43 | 63% |
| FAIL | 2 | 3% |
| 未测 | 23 | 34% |
| 阻塞 | 0 | 0% |

分类：T 25（21 PASS / 1 FAIL / 3 未测）、P 15（9 PASS / 6 未测）、A 10（7 PASS / 1 FAIL / 2 未测）、D 10（6 PASS / 4 未测）、N 8（全部未测，本机不可验证）。

**第 2 轮后**：同上分类中 T 22 PASS / 3 未测、A 8 PASS / 2 未测，合计 45 PASS / 0 FAIL / 23 未测（见 §0）。

## 2. FAIL（第 1 轮 2 条，均已在第 2 轮修复并回归通过）

### F1｜T24：390 宽移动端 /accounts 页面横向溢出

- 现象：`document.documentElement.scrollWidth = 437 > innerWidth = 390`；其余五页、1920/1440/1024 均无溢出。
- 定位（`qa/logs/cdp-overflow-probe.json`）：
  - `table.account-table` 的 `min-width:760px` 在 `.table-wrap { overflow-x:auto }` 内（表格区本身横滚，符合设计）；
  - `label.switch > input[type=checkbox]`（视觉隐藏）绝对定位后 `getBoundingClientRect().right = 437`，把**文档级**宽度撑到 437；`.switch__track`、表格单元格同样落在视口外。
- 期望：docs/07 §5 / SPEC “390 宽度无溢出遮挡，表格可横滚”；实际文档可横向滚动 47px。
- 复现：

```powershell
cd C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub
# 服务已运行在 8081（HUB_STATIC_DIR=frontend/dist）
node qa/scripts/cdp_e2e.mjs --base http://127.0.0.1:8081 --user admin --pass password123
node qa/scripts/cdp_probe.mjs http://127.0.0.1:8081
# 结果：FAIL mobile-390 accounts；probe 输出 offenders/ancestors
```

- 证据：`qa/screenshots/mobile-390-accounts.png`、`qa/logs/cdp-e2e.txt`、`qa/logs/cdp-overflow-probe.json`、`qa/api/T24.md`
- 建议：视觉隐藏 checkbox 改用 `clip-path: inset(50%)` / `width:0;height:0;overflow:hidden`（不要仅 `position:absolute` 留 1px 在布局外）；或给 `.shell`/`body` 加 `overflow-x: clip`（后者只遮症状，优先修 switch）。修后只回归 T24 四尺寸六页。
- **第 2 轮回归：PASS**。修复采用首选方案（`.switch{position:relative}` + `.switch input{clip-path:inset(50%)}`，`frontend/src/styles/tokens.css`）。`cdp_probe` 复测 390：`docScrollWidth=380`、`bodyScrollWidth=380`（视口 390，零文档级溢出）；`cdp_e2e` 四尺寸六页 **80/80 PASS**（`qa/logs/cdp-e2e-round2.txt`、`qa/logs/cdp-e2e.json`、`qa/logs/cdp-overflow-probe.json`）。

### F2｜A04：OAuth 回调端点路径与冻结契约不一致

- 契约（CONTRACT §5.3）：`GET /api/v1/authorization/callback` → 409 `AUTH_MODE_UNSUPPORTED`。
- 实现/OpenAPI：`GET /api/v1/accounts/authorization/callback`（`backend/app/api/accounts.py` router prefix `/accounts`）。
- 实测：契约路径 → `404 NOT_FOUND`；实现路径 → `409 AUTH_MODE_UNSUPPORTED`。
- 影响：低（v1 本就不实现 OAuth），但属冻结接口偏差，且后端测试 `tests/contract/test_health_openapi.py` 把错误路径写进了期望，测试本身掩盖了偏差。
- 复现：

```powershell
python qa/scripts/api_edge_checks.py --base http://127.0.0.1:8081
# FAIL A04 CONTRACT 路径 ... 404；PASS 实现路径 ... 409
```

- 证据：`qa/logs/api-edge-checks.txt`、`qa/artifacts/openapi.json`、`qa/api/A04.md`
- 建议：改路由为 `/api/v1/authorization/callback`（或由总控升版契约），并修正测试期望；修后回归 A04 + OpenAPI 路径集合。
- **第 2 轮回归：PASS**。路由改为契约路径（`backend/app/api/accounts.py`），旧路径已删除。实测：契约路径 **409 AUTH_MODE_UNSUPPORTED**、旧路径 **404 NOT_FOUND**、`/openapi.json` **200 / 24 paths**；后端 pytest **67 passed**（新增回调路径契约测试）。`api_edge_checks` 结论 PASS（8/8，`qa/logs/api-edge-checks-round2.txt`）。

## 3. PASS 摘要（关键证据）

**第 2 轮复跑（当前基线）**：

- 后端：`python -m pytest -q` → **67 passed**（`qa/logs/backend-pytest-round2.txt`），无 skip/xfail。
- 前端：`npm run test` → **44 passed**；`npm run build` 成功（`qa/logs/frontend-vitest-round2.txt`、`qa/logs/frontend-build-round2.txt`）。
- 冒烟：**19/19 PASS**（`qa/logs/smoke-round2-8081.txt`）。
- 前端 E2E（Chromium CDP，四尺寸 × 六页）：**80/80 PASS**（`qa/logs/cdp-e2e-round2.txt`）。
- 移动端 390 溢出 probe：文档级无溢出（380/390）（`qa/logs/cdp-overflow-probe.json`）。
- API 边界：**8/8 PASS**，含 A04 三项与 T16 限频（`qa/logs/api-edge-checks-round2.txt`）。

第 1 轮记录：

- 后端：`python -m pytest -q` → **66 passed**（`qa/logs/backend-pytest.txt`）；无 skip/xfail。
- 前端：`npm run test` → **44 passed**；`npm run build` 成功（`qa/logs/frontend-vitest.txt`、`frontend-build.txt`）。
- API 核心：41/41 检查 PASS（T01–T06/T09/T12/T15–T19/T21/T25、A01/A05）；`qa/logs/acceptance-api.txt`。
- 崩溃恢复：QUEUED / RUNNING 过期租约 / SENT_UNKNOWN 三场景全 PASS；SENT_UNKNOWN 终态 NEEDS_HUMAN、幂等键不变、claim 写尝试 0（`qa/logs/crash-recovery.jsonl`）。
- 并发：10 账号并发 POST，job 数 23→23、10 个互异 job_id、dedup 无重复（`qa/logs/T23-concurrency.json`）。
- 单实例锁：第二实例同库启动被明确拒绝（`qa/logs/T22-second-worker.err.log`）。
- 安全：错 CSRF/伪造 Origin → 403；登出 → 401；登录限频第 10 次起 429；token 注入串不回显、DB 密文无明文、audit_log 记 redacted（`qa/logs/api-edge-checks.txt`、`acceptance-api.txt`）。
- 网络：静态扫描 0 FAIL（仅测试里 2 条 synthetic WARN）；守卫自检在 DNS 阶段阻断 `example.com`；真实平台 host 请求 0（`qa/logs/network-guard*`）。
- 前端 E2E（Chromium CDP，四尺寸 × 六页）：80 项 79 PASS；六页可渲染、关键词正确、状态映射（领取成功/今日已领/契约变化）正确、控制台异常 0（`qa/logs/cdp-e2e.txt`、`qa/screenshots/24 张`）。
- 冒烟：总控干净实例 8080 **19/19**（`qa/logs/smoke-integration-8080.txt`）；在 QA 破坏性测试库上为 18/19，唯一失败是临时账号导致“账号数=18”，属测试数据产物，不是产品缺陷。
- 部署：`deploy/` 静态审查通过 docs/08 安全基线；8 条文档/模板风险见 `qa/deploy-review.md`，Docker 实跑未测。

## 4. 未测（23 条）与原因

| 范围 | 条目 | 原因 / 缺口 |
|---|---|---|
| 后端故障夹具 | T08、T13、T14 | 无 429/9074、凭据版本变更、恶意重定向/超大 body 的 synthetic 夹具；不拿真实平台测试 |
| 平台特殊用例 | P01、P02、P04、P06、P08、P10 | WorkBuddy/MiniMax/LobsterAI/Trae/Qoder 的字段级异常夹具后端未提供；seed 只有 §8 两账号结果 |
| 整体 Gate | A03、A06 | 未连续跑 3 个业务日；未做 72h 内存/2C2G 实测 |
| Docker/部署 | D02、D03、D05、D08 | 本机无 Docker；无 HTTPS 反代/TLS 真实链路 |
| 本机不可验证 | N01–N08 | 真实授权/真实签到/真实余额/72h/Docker/HTTPS/真实通知/设备风控；替代证据见矩阵 §6 |

## 5. 观察（非 FAIL，供总控判断）

1. **seed 后启动即自动排队 10 个签到**：`seed-demo` 创建的 schedule 默认 enabled，APScheduler 启动扫描后 10 个账号当天 job 全部自动执行。演示“手动立即签到”时多数会返回既有 job（幂等正确），但首次体验可能意外。若希望演示为“手动触发”，可让 seed 的 schedule 默认 disabled 或错开时间。
2. **测试基线漂移**：`tests/contract/test_health_openapi.py` 将回调路径固化为 `/api/v1/accounts/authorization/callback`，与 CONTRACT 不一致（F2 的根因之一）。**第 2 轮已随修复更正，pytest 67 passed**。
3. **前端 E2E 方式**：本轮 npm 缓存无 Playwright 包且禁止联网，改用本机 Chromium 159 + 原生 CDP（`qa/scripts/cdp_e2e.mjs`），覆盖等价；`qa/package.json`/`playwright.config.ts` 仍保留，待允许安装时可切换官方 Playwright。
4. **Docker 路径风险**：`docker compose -f deploy/compose.yml` 从项目根执行时，`./data`、`./secrets` 相对 `deploy/` 解析，与 README 在根目录创建不一致（`qa/deploy-review.md` R2），实跑前需修正。

## 6. 证据索引

| 内容 | 路径 |
|---|---|
| 矩阵（68 条，含 §9 可执行命令） | `qa/TEST-MATRIX.md` |
| 逐项证据（60 个 T/P/A/D 文件） | `qa/api/*.md` |
| 后端 pytest | `qa/logs/backend-pytest.txt` |
| 前端 test/build | `qa/logs/frontend-vitest.txt`、`qa/logs/frontend-build.txt` |
| 核心 API 验收 | `qa/logs/acceptance-api.txt`、`acceptance-api.json` |
| API 边界/限频/回调 | `qa/logs/api-edge-checks.txt` |
| 崩溃恢复 | `qa/logs/crash-recovery.jsonl`、`qa/tmp/crash-*.json` |
| 并发/幂等 | `qa/logs/T23-concurrency.json` |
| 网络守卫 | `qa/logs/network-guard-report.json`、`network-guard-selftest.txt` |
| 四尺寸六页 | `qa/logs/cdp-e2e.txt`、`qa/screenshots/*.png` |
| 溢出定位 | `qa/logs/cdp-overflow-probe.json` |
| 冒烟（干净实例） | `qa/logs/smoke-integration-8080.txt` |
| OpenAPI 导出 | `qa/artifacts/openapi.json` |
| 备份/丢密钥 | `qa/artifacts/db-backup/hub-backup.db`、`qa/logs/T20-missing-key.err.log` |
| 部署静态审查 | `qa/deploy-review.md`、`qa/api/D01.md` |

第 2 轮新增/覆盖证据：`qa/logs/backend-pytest-round2.txt`、`frontend-vitest-round2.txt`、`frontend-build-round2.txt`、`smoke-round2-8081.txt`、`cdp-e2e-round2.txt`、`api-edge-checks-round2.txt`、`cdp-e2e.txt`/`cdp-e2e.json`/`cdp-overflow-probe.json`（第 2 轮覆盖写）、`qa/screenshots/*.png`（第 2 轮覆盖写）。

## 7. 建议下一步

1. ~~修 F1/F2 并回归~~ 已完成：F1/F2 第 2 轮回归 PASS，矩阵 45 PASS / 0 FAIL / 23 未测。**当前无开放 FAIL**。
2. 后端补 synthetic 故障夹具（401/403/429/9074/超时/字段缺失/credential 版本变更/恶意响应），解锁 T08/T13/T14 与 P01/P02/P04/P06/P08/P10（这是 23 条未测中最大的一块）。
3. 若需要 3 天/72h 结论，提供可加速时钟或允许长跑；否则 Gate 只能保留“未测”。
4. Docker 实跑需另找具备 Docker 的验收机；本机结论仅为静态审查。
