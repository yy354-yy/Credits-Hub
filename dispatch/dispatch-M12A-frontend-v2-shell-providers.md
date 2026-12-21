# M12-A 前端重构 v2.0 阶段一：AppShell 遮挡修复 + 供应商目录/详情（P0-1～P0-3）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：仅 `frontend/**`（含 `frontend/src`、`frontend/dist`）。不改 `backend/`、`tests/`、`qa/`、`docs/`、`CONTRACT.md`、`PROGRESS.md`、`README.md`、`dispatch/`。
需求全文：`C:/Users/Administrator/Desktop/11.md`（业主方案 v2.0，先完整读一遍；本次只做其中 P0-1～P0-3，其余留后续阶段）。

## 0. 前置事实（总控已核对，以此为准）

- 运行中的后端 `http://127.0.0.1:8080` 实际提供（以它为准，`backend/openapi.json` 落后，不要据此判断缺接口）：
  `/api/v1/{platforms, accounts, accounts/{id}, accounts/{id}/schedule, accounts/{id}/validate,
  accounts/{id}/authorization, .../authorization/{start,token,session,cli,status},
  authorization/callback, balances, balances/history, jobs, jobs/{id}, jobs/{id}/cancel,
  jobs/balance, jobs/checkin, summary, settings, auth/{login,logout,session}, notifications/test}`
- 现有前端为 M11 后的五页：`/login`、`/`（总览）、`/accounts`、`/schedule`、`/records`、`/settings`；`/balances`、`/runs` 已重定向。
- 本阶段不做后端改造。任何方案要求但后端没有的能力，一律标「待接入」并在回报里列为阻塞项，禁止用 Mock/假数据冒充。

## 1. P0-1 盘点（先做，不要先写 UI）

产出 `frontend/REPORT-M12A.md` 第 1 节：现有组件/视图/路由/store/api client 清单，与 11.md §11 接口映射表逐条对照（实际端点 → 前端调用点 → 缺什么）。映射以运行中 OpenAPI 与真实响应为准；字段缺失保持 null，不编造。

## 2. P0-2 AppShell 与视觉基线

按 11.md §3、§4 实施：

1. 双层 Grid：外层 `侧栏 232px | 主区`，主区 `64px 顶栏 + 唯一滚动容器`；删除现有可能造成「固定顶栏遮挡标题」的绝对定位/负 margin/重复滚动容器；`html,body,#app` 高度收敛；`100dvh`。
2. 侧栏折叠 68px、移动端（<768）覆盖式抽屉 + 汉堡、焦点返还；折叠状态持久化。
3. 路由顺序与名称按 §2：工作台（总览 `/`、供应商 `/providers`、供应商详情 `/providers/:providerId`、账号管理 `/accounts`）、任务管理（签到任务 `/schedule`、执行记录 `/runs` → 建议改回独立页并保留 `/records` 重定向）、系统（`/settings`）。旧路由 `/balances`、`/records`、`/logs`、`/tasks` 必须 301 到新位置或保留兼容，无 404。
4. 主题令牌按 §4.1 全量落到 `styles/tokens.css`（暗/浅双套），组件不得硬编码色值；字体层次按 §4.2；动效 160–200ms，`prefers-reduced-motion` 生效。
5. 顶栏含面包屑（低权重）、调度在线状态、刷新、主题、admin；侧栏底部不再常驻只读提示与版本号（版本移入设置「关于」）。

## 3. P0-3 供应商目录与详情

### 3.1 `/providers`

- 数据源 `GET /api/v1/platforms` + `GET /api/v1/accounts`（真实字段映射，若有聚合 `GET /summary` 可用于计数）。
- 顶部仅三个摘要（平台总数 / 已配置 / 绑定账号），不随筛选变化；卡片数量由后端真实结果决定，不写死 8。
- 搜索（名称/别名，300ms debounce）、绑定状态、区域筛选，状态写 route query 并可恢复；清除筛选。
- 列数：≥1200px 4 列（上限）、820–1199 3 列、540–819 2 列、<540 1 列；卡片整卡 router-link 可键盘进入。
- 双轴状态按 §5.2：系统能力（AVAILABLE/PARTIAL/NOT_IMPLEMENTED/DISABLED）× 用户绑定（NO_ACCOUNTS/HAS_ACCOUNTS/NEEDS_ATTENTION），映射集中在 `statusMap.ts`。
- 状态未知显示「—」，不支持签到显示「仅查询」，不得出现「模拟」常驻标记；演示数据仅 `VITE_ENABLE_SIM=1` 时全局明确标识。
- 骨架与三种空/错态；未接入平台可进详情但禁用「添加账号」并说明原因。

### 3.2 `/providers/:providerId`

- 头部：平台名、区域、授权方式摘要；主按钮「添加账号」（本阶段可先接 M11 既有创建流程/入口，或标待接入并保持禁用），次按钮刷新余额。
- 四个摘要：账号总数 / 已授权 / 今日签到 / 待处理。
- Tab：账号列表 / 额度明细 / 执行记录 / 平台接入说明；tab 写 query；切换供应商必须 AbortController 取消上一平台请求并重置 `platform_id`；直接刷新还原 tab；无效 providerId 显示错误态 + 返回入口。
- 账号卡片字段分层按 §6.2（头部/主体/辅助行/操作区）；未知额度 `—`，0 只有后端真实返回 0 才显示 0；未授权但有历史快照标「历史数据」。
- 分页接后端 cursor/真实分页，不在前端一次拉全量；>900px 两列卡片，窄屏一列。

## 4. 硬性约束

- 真实登录、签到权限、额度查询三者独立；平台是否支持由后端能力数据决定，不把研究结论当已接入。
- 未授权不自动签到；不展示未验证的网页登录签到入口；不伪造官方 Logo；不嵌入任意 iframe；不管理第三方 Token 原文与终端命令。
- 所有第三方内容按文本渲染，禁止 `v-html`；401 只影响业务态，不得注销 admin 会话。
- 不引入第二套 UI 库、不引入公网字体/图标/CDN；沿用现有珍珠黑与图标体系。
- 不重建工程、不换路由模式、不改后端与数据库。

## 5. 验证与回报

- `cd frontend && npm run build`（含 vue-tsc）与 `npm run test` 全绿；重建 `frontend/dist`。
- 用真实后端（8080 已在运行）在 1440×900、1280×800、1024×768、390×844 下自查：顶栏不遮挡标题与主操作、无全页横向滚动、侧栏折叠重算网格、供应商卡片可进详情、直接刷新详情可恢复；记录截图路径（放 `frontend/` 下或给绝对路径，别写 qa/）。
- 回报给额度总控：改动文件清单、新增/删除路由、接口映射结果与「待接入」清单、双宽度结论、未测项、回滚方式。不要汇报未验证的「已完成」。
- 本阶段完成后停手，等待总控派 M12-B（授权抽屉、账号卡片/表格、全局账号页）与 M12-C（总览/任务/记录/设置、移动端与键盘）。
