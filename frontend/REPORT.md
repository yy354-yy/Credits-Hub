# frontend/REPORT.md — M3 六页控制台交付（额度前端）

日期：2026-12-16｜范围：仅 `frontend/**`｜契约：`CONTRACT.md`（FROZEN internal-v1）｜禁用清单：`BANLIST.md`

## 1. 交付摘要

- Vue 3.5 + TypeScript + Vite 6 + Pinia + Vue Router；原生 `fetch` 封装（`credentials:"include"`、CSRF、401 跳登录、AbortController）。
- 六页：`/login`、`/`（总览）、`/accounts`、`/balances`、`/schedule`、`/runs`、`/settings`（六页 = 总览/账号平台/额度/调度/运行记录/设置）。
- 暗色默认 + 浅色切换（`data-theme`），变量严格取自 `docs/07 §3`；localStorage 只存主题与侧栏折叠。
- 自建内联 SVG 图标（`src/components/icons/paths.ts` + `AppIcon.vue`），无网络字体/图标/CDN；字体为系统栈。
- 金额/积分按十进制字符串展示，未知一律 `—`；单位分开、不跨单位求和；模拟任务常驻“模拟”标记。
- 默认走真实 `/api/v1`（Vite 代理 `127.0.0.1:8080`）；仅显式 `VITE_API_MOCK=1` 时启用与契约一致的本地 mock，供后端未就位时演示/自测。

## 2. 页面与已实现行为

| 页面 | 已实现 |
|---|---|
| `/login` | 表单、加载态、登录失败统一提示（不区分用户名/密码）、429 提示；登录后取 `GET /auth/session` 存 store；已有会话访问自动进总览；主题切换 |
| `/` 总览 | `StatStrip` 四项（覆盖平台、今日已确认签到、待处理、下一次执行）；每平台余额卡（单位分开、`—` 未知、stale 灰显+时间、完整性、模拟标签）；最近执行列表；待处理卡（人工/漂移/授权/到期，带跳转）；`DriftBanner`；30s 稳态刷新 |
| `/accounts` | 平台卡片（地区/许可/授权方式/能力/真实开关禁用+原因/人工平台提示）；账号列表（脱敏主体、授权状态、资格、启停开关）；新建账号；模拟授权（`MOCK_TOKEN` 一次性输入、不回显、提交后立即清空）；撤销授权；归档二次确认；单账号签到/查余额/校验 |
| `/balances` | 按账号余额卡（最后查询、可信度、stale）；额度包到期按真实 `expires_at` 排序、无日期标“到期未知”；同单位历史表 + 趋势图；缺失日期不回填 0；单账号查余额 |
| `/schedule` | 账号选择、时区/主时间/兜底/时间窗/启用编辑；下次执行预览（服务端值）；422 就地报错 + 客户端前置校验；全局暂停开关；单账号立即签到 |
| `/runs` | 日期/平台/状态筛选（同步 URL）、cursor 分页（上一页/下一页）、脱敏表格、30s 静默刷新；`TaskDrawer` 2s 轮询（页面隐藏暂停、终态停止、3 分钟上限）、阶段时间线、错误解释、`trace_id` 复制；取消仅 QUEUED，409 显示失败而非成功 |
| `/settings` | 时区、暂停、保留天数、通知方式/测试通知（409 显示“未配置”）、`/health/ready` 服务状态、模拟/真实模式与平台许可清单（真实开关只读，写明“未获许可，仅模拟”）、退出登录 |

通用：加载 skeleton、空状态、可重试错误、403/无权限文案、无资格/等待窗口/未知余额/过期快照各自独立呈现；≤767 抽屉侧栏、单列卡片、表格横滚；状态一律“图标 + 文字 + 颜色”。

## 3. 实际运行命令与输出摘要

在 `frontend/` 下执行（Node 24.16.0 / npm 11.13.0，Windows）：

```text
> npm install --no-audit --no-fund
added 98 packages in 2m
（package-lock.json 已生成，依赖钉版本：vue 3.5.13 / vue-router 4.5.0 / pinia 2.3.0 / vite 6.0.5 / vitest 2.1.8 / vue-tsc 2.1.10 / typescript 5.7.2）

> npm run build
vue-tsc --noEmit -p tsconfig.app.json && vite build
✓ 130 modules transformed.
dist/index.html 0.55 kB · dist/assets/index-*.js 128.53 kB（gzip 50.91 kB）
✓ built in 665ms

> npm run test
✓ tests/status.spec.ts (13 tests)
✓ tests/polling.spec.ts (4 tests)
✓ tests/client.spec.ts (8 tests)
✓ tests/format.spec.ts (11 tests)
✓ tests/mock.spec.ts (8 tests)
Test Files 5 passed (5) | Tests 44 passed (44)
```

测试覆盖：状态映射（15 状态中文/图标/终态判定/未知兜底）、CSRF 与 401（清 token、跳登录回调、429 不重试、problem+json 解析）、金额 `null → —` 与千分位、轮询停止/隐藏暂停/poke、mock 与契约一致性（8 平台 10 账号、202→轮询终态、取消 409、stale、422/409、单位不合并）。

### 运行时冒烟（本机 headless Chrome，仅验证，不作为正式 E2E）

`VITE_API_MOCK=1 npm run dev`（`http://127.0.0.1:5173`），登录 mock 账号 `admin / admin12345` 后以 CDP 实测：

- 六页均可导航；控制台无 JS 异常、无 404 资源（已内置本地 `favicon.svg`）。
- 1440/1920/1024/390（窄屏 390px 布局视口）总览均无横向溢出；390px 账号页表格在容器内横滚，页面无溢出；移动端侧栏抽屉可打开。
- 运行记录抽屉：轮询到“契约变化”、显示阶段与 `trace_id`，打开时锁定背景滚动。
- 账号页“签到”：202 仅提示“已入队”，抽屉先显示“排队中”，轮询后变“领取成功”；错误提示不冒充成功。
- 调度：下次执行预览显示服务端 `next_run_at`；兜底 09:00 早于主时间 10:20 时字段就地报“兜底时间不得早于主时间”。
- 设置：非法时区返回 422 并显示校验失败；正常保存提示“设置已保存”；未配置通知点“发送测试通知”显示“通知未配置”，不显示成功；全局暂停保存生效。
- 主题切换后 `data-theme` 变化，localStorage 仅 `hub.theme`（折叠时另有 `hub.sidebar-collapsed`）。

## 4. 与契约 / 边界的一致性

- 字段、枚举、状态码严格按 `CONTRACT.md`；未自造字段，未渲染未知字段。
- 不跨单位求和/折算；未知值不显示 0；模拟结果含 `live:false`，持续显示“模拟”。
- `POST /jobs/*` 202 不 toast 成功，轮询到终态再给结论；`LIVE` 一律显示“未获许可，仅模拟”。
- 无 `v-html`；无控制台日志；无外网字体/图标/CDN；无真实平台请求、无凭据采集、未 git/部署/推送。
- 写入范围仅 `frontend/**`；`docs/`、`backend/`、`tests/`（后端）、`qa/`、`deploy/`、根目录文档均未改动。

## 5. 未测项（如实列出）

- 与真实后端联调：本次交付与冒烟未依赖后端运行，也未对真实 `/api/v1` 发起请求；仅用契约一致的 mock 做运行时验证。默认构建与开发服务器仍指向真实 `/api/v1`（代理 `127.0.0.1:8080`）。
- 正式浏览器 E2E、axe/色弱与键盘全链路审计、Firefox/Safari、真机移动端：由验收阶段执行（本轮只做 headless 冒烟）。
- 生产静态挂载（`HUB_STATIC_DIR` + SPA fallback）与 Docker：本机无 Docker，未测。
- 真实 Webhook/邮件通知：本轮允许清单为空，仅验证“未配置 → 409 → 界面显示未配置”。
- 后端侧异步失败/超时/对账路径（T05/T10/T11 等）只按契约做了前端呈现，未与真实后端联调。

## 6. 风险与说明

- mock 会话保存在内存，刷新页面会回到登录（真实后端使用 HttpOnly Cookie 不受影响）；mock 仅用于开发演示，默认构建不启用。
- mock 的额度包到期、历史快照为按契约构造的 synthetic 数据，页面持续标“模拟”，不得当作真实额度证据。
- 服务端 422 仅返回 `code/message`，前端按文案中出现的字段名做就地标注；若后端改为结构化字段错误，需要同步调整（建议在契约 v1.1 明确 `errors[]`）。
- 表格在 390px 采用容器内横滚并给出提示；复杂操作（更多菜单）依赖纵向空间，极端字体缩放下仍需验收复核。
- 浏览器本地仅保存主题与侧栏折叠；其余状态均为内存，退出登录后清空。

## 7. 本地运行

```bash
cd frontend
npm ci            # 或 npm install
npm run dev       # 真实后端模式：/api、/health 代理到 127.0.0.1:8080
VITE_API_MOCK=1 npm run dev   # 后端未就位时的本地演示（登录 admin / admin12345）
npm run build     # 产出 frontend/dist
npm run test      # Vitest
```

## 8. QA R1-F1 横向溢出修复核对（2026-12-16）

- 问题：390×844 宽度下 `/accounts` 文档 `scrollWidth=437`，根因为 `.switch` 内视觉隐藏的 `<input type="checkbox">` 绝对定位且未收敛，撑宽文档。
- 修复由额度总控直接改 `src/styles/tokens.css`，额度前端本轮未改该文件：`.switch` 设 `position: relative`；`input` 设 `position:absolute; inset:0 auto auto 0; width/height:1px; opacity:0; clip-path: inset(50%); pointer-events:none`。采用 clip-path + 1px 方式隐藏，未使用 `body { overflow-x: hidden }` 掩盖；全库检索无 body 级 overflow 隐藏。
- 只读核对结论：
  - 点击：`AccountsView` 的 `<label class="switch">` 直接包裹 input 与 `.switch__track`，点击标签任意位置由 label 激活 checkbox；`pointer-events:none` 只影响指针直接命中 input，不影响 label 转发点击。
  - 键盘：input 未用 `display:none`/`visibility:hidden`/`tabindex=-1`，仍可 Tab 聚焦；`:focus-visible` 规则 `.switch input:focus-visible + .switch__track` 在轨道上给 2px 轮廓；禁用态 `input:disabled` 不可聚焦且轨道降透明度。
  - 溢出：input 绝对定位在 `position:relative` 的 label 内，1px 且被 clip-path 裁剪，不再产生 437px 文档宽；`.table-wrap` 的 `overflow-x:auto` 仅负责表格容器内横滚。
  - 回归：本轮 `npm run test` 5 个测试文件、44 个用例全部通过；额度总控已重建 dist 并完成 4 宽度 × 六页 CDP 80/80 通过（据其回报）。
- 结论：F1 修复方式符合要求，前端无需再改；后续新增视觉隐藏控件沿用同一 clip-path + 1px 模式，不以 body overflow 兜底。

## 9. 返工 R3：模拟授权入口不可发现（2026-12-16）

### 9.1 改动文件（仅 `frontend/**`）

| 文件 | 改动 |
|---|---|
| `src/views/AccountsView.vue` | ① 操作列对 `auth_status === 'UNCONFIGURED'` 的账号，在「签到」前直接渲染主按钮「模拟授权」（`btn btn--sm btn--primary auth-btn`，`key` 图标），点击调用同一个 `openAuth(account)`，与「更多 → 模拟授权」完全一致；② 「更多」菜单里「模拟授权」仅对非 `UNCONFIGURED` 账号保留（重新授权），校验授权/撤销授权/调度设置/归档账号不变；③ 页面提示条新增「启用与授权顺序」块（`.order-hint`）：先开「启用」开关、再点「模拟授权」，并写明「校验授权」长时间排队通常是账号未启用；④ 空状态文案改为同一顺序。 |
| `src/components/NewAccountDialog.vue` | 创建成功 toast 改为「账号已创建：未配置授权，请先打开该行「启用」开关，再点「模拟授权」录入一次性令牌」；弹窗说明补同一顺序。 |
| `src/components/AuthTokenDialog.vue` | 顶部新增模拟授权说明块（`.auth__sim`，盾牌图标 + 左边框）：明确「这是模拟授权，不是真实平台登录」，平台未取得官方集成许可、系统不接收真实账号密码/短信验证码/Cookie，真实平台需扫码或短信验证码登录而 v1 按边界不实现，令牌只用于驱动模拟签到/查余额、任意 8 位以上字符串即可。未新增任何跳转平台扫码/登录的按钮或外链。 |
| `dist/` | 已用 `npm run build` 重建（`dist/index.html` 0.67 kB、`dist/assets/AccountsView-*.js` 18.99 kB、`AccountsView-*.css` 3.95 kB）。 |

未改：API 调用、类型/字段、状态枚举、`AuthTokenDialog.vue` 的一次性录入与明文不保留逻辑（提交后立即清空、`type="password"`）、`tokens.css`、后端与根文档。

### 9.2 命令与真实输出

```text
> npm run build
> vue-tsc --noEmit -p tsconfig.app.json && vite build
vite v6.0.5 building for production...
✓ 130 modules transformed.
dist/index.html 684 B │ gzip: 0.46 kB
dist/assets/AccountsView-BOyP5TCI.js 18.99 kB │ gzip: 7.79 kB
dist/assets/AccountsView-BtE3Crdi.css 3.95 kB │ gzip: 1.06 kB
dist/assets/index-DVbRGgX7.js 128.53 kB │ gzip: 50.90 kB
✓ built in 885ms

> npm run test
 Test Files  5 passed (5)
      Tests  44 passed (44)
   Duration  4.53s
```

### 9.3 运行时核对（本机 headless Edge，`VITE_API_MOCK=1`，仅验证）

mock 基线 10 个账号全为 `VALID`，故在页面上新建一个账号（`R3-未授权-验证`）得到 `UNCONFIGURED` 行后断言：

- 1440×900：文档 `scrollWidth=1440 = innerWidth`，无横向溢出；新行「授权」列为「未配置」；行内「模拟授权」`display/visibility` 正常、矩形 87×30、位于 `.table-wrap` 内，可见；「更多」菜单项为 校验授权/撤销授权/调度设置/归档账号（无重复「模拟授权」）；「启用」开关可见。
- 390×844：文档 `scrollWidth=390 = innerWidth`，页面无横向溢出；`.table-wrap` 内横滚保持（`scrollWidth 873 > clientWidth 324`），行内「模拟授权」仍在容器内、尺寸 87×32、横滚后可达且可点；开关与「更多」仍可见。
- 点击行为：390 下点行内「模拟授权」打开 `AuthTokenDialog`，标题「模拟授权」、账号 meta 正确、令牌框 `type=password`，与菜单入口一致；弹窗打开时文档宽仍为 390。
- 已授权账号（`VALID`）行：不显示行内按钮，「更多」菜单仍含「模拟授权」（重新授权），1440 无溢出；`VALID` 行菜单 5 项、`UNCONFIGURED` 行菜单 4 项（对照断言）。
- 新账号创建 toast 实测文案含「先打开该行「启用」开关，再点「模拟授权」」；页面提示条 `.order-hint` 可见且含同样顺序与「排队通常是账号未启用」。
- 全程 `Runtime.exceptionThrown` / `console.error` 计 0。

### 9.4 本轮未测项

- 与真实后端联调（本轮仍只用契约一致的 mock；未对真实 `/api/v1` 发起请求）。
- 真实浏览器键盘全链路与 axe 审计、Firefox/Safari、真机移动端：沿用验收阶段执行；本轮只做无头 Edge 的 DOM 断言，截图仅存本机临时目录，未入仓。
- 后端「账号未启用时校验任务排队」的真实表现未验证，本轮只按其文案提示呈现。

### 9.5 补充要求：授权对话框标明模拟授权（2026-12-16）

- 文案：`AuthTokenDialog.vue` 内容区首个子元素为 `.auth__sim` 说明块，标题「这是模拟授权，不是真实平台登录」，正文写明「现有平台未取得官方集成许可，系统不接收真实账号密码、短信验证码或 Cookie。真实平台需要扫码或短信验证码登录，v1 按边界不实现。这里的令牌只用于驱动模拟签到/查余额，填任意 8 位以上字符串即可。」
- 未新增任何平台扫码/登录跳转按钮或外链；弹窗按钮仍为「取消」「提交并校验」；令牌框仍 `type="password"`、一次性提交后清空。
- 无头 Edge 实测（mock，新建 `UNCONFIGURED` 账号后点行内「模拟授权」）：
  - 1440×900：弹窗 500×663，说明块位于内容首位、可见（458×128）；文档 `scrollWidth=1440`，无横向溢出；外链数 0。
  - 390×844：弹窗 366×717 在视口内，说明块 324×148 可见、无文字截断溢出；文档 `scrollWidth=390`；外链数 0；内容高度 642 未超弹窗最大高度。
  - 两宽度均无 `console.error` / 未捕获异常。

## 10. M10-C：真实授权（CLI 登录态）入口与状态展示（2026-12-16）

### 10.1 改动文件（仅 `frontend/**`）

| 文件 | 改动 |
|---|---|
| `src/api/types.ts` | 新增 `AuthorizationMode`（`MOCK_TOKEN`/`SESSION_JSON`/`CLI_AUTH`）、`ExternalAccount`、`ProbeResult`、`AuthorizationStatus`、`CliAuthorizationResponse`；旧字段 `format`/`expires_hint` 仅作兼容，不用于推断 mode。 |
| `src/api/endpoints.ts` | 新增 `startCliAuthorization`（`POST /accounts/{id}/authorization/cli`，带 CSRF）与 `getAuthorizationStatus`（`GET /accounts/{id}/authorization/status`）。 |
| `src/stores/accounts.ts` | 新增 `statuses`/`statusesUnavailable`/`statusLoading` 与 `loadStatuses()`：并发拉取已授权账号的状态；全部 404 时只置降级标记，不写 `error`、不弹错。撤销/归档后状态自动收敛。 |
| `src/utils/status.ts` | 新增 `authorizationModeLabel`（只认三个契约值，未知不渲染）、`authorizationExpiry`（过期=danger、≤72h=warning、其余=muted）与 `describeCliAuthError`（`CLI_AUTH_MISSING`/`CLI_AUTH_INVALID`/`CLI_AUTH_REJECTED`/404 各有如实文案）。 |
| `src/components/CliAuthDialog.vue`（新增） | CLI 专用弹窗：标题「读取 CLI 登录态」，说明「读取本机官方 CLI 已完成的登录态，不接触密码与验证码」，给出 `codebuddy` → `/login` 步骤；无任何外链、无凭据输入框；失败保留弹窗以便重试。 |
| `src/views/AccountsView.vue` | 操作列对 `workbuddy_cn` 增加「读取 CLI 登录态」按钮；「授权」列展示 `mode`、脱敏外部账号与 `expires_at` 提示；成功 toast「已读取本机 CodeBuddy CLI 登录态，正在校验」并刷新列表；header/安全提示改为 v2 边界（真实写入仍受许可与开关约束）。 |
| `src/mock/index.ts` | 实现 mock 的 `/authorization/cli` 与 `/authorization/status`；`acct-workbuddy-1` 成功、`acct-workbuddy-2` 固定返回 409 `CLI_AUTH_MISSING` 以演示错误路径；非 WorkBuddy 返回 409 `AUTH_MODE_UNSUPPORTED`；种子含 CLI 方式/外部账号/到期样例。 |
| `tests/status.spec.ts`、`tests/mock.spec.ts`、`tests/store.spec.ts`（新增） | 覆盖方式中文/未知 mode、到期分级、CLI 错误与 404 文案、mock 成功/409 路径、store 状态端点 404 静默降级与成功缓存。 |
| `dist/` | `npm run build` 已重建（`AccountsView-*.js` 24.32 kB、`AccountsView-*.css` 5.88 kB）。 |

未改 `backend/`、`tests/`（后端）、`qa/`、`docs/`、根文档与 `tokens.css`；未新增依赖、外链、真实凭据或真实平台请求。

### 10.2 命令结果

```text
> npm run test
Test Files  6 passed (6)
     Tests  50 passed (50)

> npm run build   # vue-tsc --noEmit + vite build
✓ 133 modules transformed
✓ built in 892ms
```

### 10.3 运行态核对（VITE_API_MOCK=1，本机 headless Chromium + CDP，19/19 PASS）

- 1440×900 与 390×844：`/accounts` 文档 `scrollWidth == innerWidth`（1440/1440、390/390/390），无横向溢出；表格仍只在 `.table-wrap` 内横滚。
- 授权列实测出现「方式：CLI 登录态」与「外部账号：模拟-Buddy（wb_…7c）」，到期文案按 `expires_at` 分级。
- 390 点击「读取 CLI 登录态」：弹窗 366px 宽、left=12/right=378，在视口内；含 CLI 专用说明且不含「这是模拟授权…」；弹窗打开时文档仍为 390，无溢出。
- 成功路径：提示「已读取本机 CodeBuddy CLI 登录态，正在校验」，切页返回后仍保持登录、状态可刷新；无假失败文案。
- 错误路径（`acct-workbuddy-2`）：409 `CLI_AUTH_MISSING` 显示「未找到本机 CodeBuddy CLI 登录态…」，弹窗保留可重试，不冒充成功。
- 全程 `Runtime.exceptionThrown` / `console.error` 为 0；未发现外链、凭据回显或 localStorage 写入。

### 10.4 后端未就绪时的降级

- `GET .../authorization/status` 全部 404：`loadStatuses` 只置 `statusesUnavailable=true`，账号页显示一行「授权方式与到期信息暂不可用：当前后端未提供授权状态端点（404）」；授权列回退为原有状态徽标，不报错、不阻塞列表。
- `POST .../authorization/cli` 404：弹窗提示「当前后端尚未提供 CLI 授权端点（404）…本次未读取任何凭据，也未做修改」，弹窗不关闭、无假成功。
- 409 `CLI_AUTH_MISSING`/`CLI_AUTH_INVALID`/`CLI_AUTH_REJECTED`：分别提示运行 `codebuddy` 并 `/login`、登录态无效需重登、官方拒绝（401），均未自动重试或写入。

### 10.5 本轮未测项

- 未对真实后端发起请求（后端 CLI 端点尚未就绪）；真实 `codebuddy` 登录态读取与 401 探测由后端/验收阶段验证。
- 真机移动端、Firefox/Safari、键盘全链路与 axe 审计沿用验收阶段执行。

## 11. M11 返工：去掉模拟界面，四页直给（2026-12-17）

业主要求原话：整个界面全是模拟，布局乱、看不懂。目标：没读过文档的人打开就知道「今天签了没、哪个没签、点哪里签」。

### 11.1 页面结构（M11 五页：总览 / 账号 / 调度 / 记录 / 设置）

| 路由 | 页面 | 回答的问题 |
| --- | --- | --- |
| `/` | 总览 | 今天签了没？还有几件要处理？一键全部签到 |
| `/accounts` | 账号 | 哪个账号没签、没登录；每行三个按钮 登录 / 签到 / 查额度 |
| `/schedule` | 调度 | 每个账号的时区、主时间、兜底时间、时间窗、启用开关与下次执行，可就地改并保存 |
| `/records` | 记录 | Tab1 运行记录（默认只看需要关注的失败与异常）；Tab2 额度历史与到期 |
| `/settings` | 设置 | 全局运行（时区/全局暂停/保留天数）、通知、平台开关（只读）、危险操作 |
| `/login` | 登录 | 进入前登录 |

- 旧页已合并/取消：额度页 → 余额并入账号行 + 记录 Tab2；平台页 → 平台信息进账号分组标题；调度页保留独立页面（`/schedule`），账号行「更多 → 签到时间」仍可单独改一个账号。
- 兼容跳转：`/balances → /records?tab=balances`、`/runs → /records`。

### 11.2 删除的页面与组件

- 视图：`BalancesView.vue`、`RunsView.vue`（`ScheduleView.vue` 在 11.9 恢复为独立页）。
- 组件：`BalanceTile.vue`、`ExpiryList.vue`、`PlatformCard.vue`、`StatStrip.vue`、`DriftBanner.vue`、`CliAuthDialog.vue`。
- 样式：`.tag-sim` 及各处「模拟」标签样式已移除。

### 11.3 去模拟口径

- 默认界面不出现「模拟」二字：无 `tag-sim`、无「模拟授权」入口、无「模拟证据」。本地 mock 只在 `VITE_API_MOCK=1` 时由开发自测启用，正常构建走真实 `/api/v1`。
- 凭据来源以「登录」为主路径：账号行点「登录」= `POST /api/v1/accounts/{id}/authorization/cli` 读取服务器上 CodeBuddy CLI 的登录态；401/409 如实说明。
- 授权展示：已登录 / 未登录 / 登录已过期 + 方式（CLI 登录态 / 浏览器会话）；旧一次性「模拟令牌」只在 `VITE_ENABLE_SIM=1` 时出现。
- `live_enabled=false` 只显示灰色「仅查询」小标签，不再有红色警告横幅。

### 11.4 文案（枚举留在详情里）

`NEEDS_HUMAN→需要你处理`、`DRIFT→结果对不上`、`WAIT_WINDOW→还没到时间`、`INELIGIBLE→无资格`、`AUTH_REQUIRED→登录已过期`、`ALREADY→今天已签`、`SUCCESS→已签到`、`INACTIVE→活动未开放`、`RECONCILE→核对中`、`RETRY_WAIT→稍后重试`。枚举名、`trace_id`、`safe_code` 只在任务详情抽屉出现。

### 11.5 操作与反馈

- 总览「全部签到（N）」：一次提交全部可签账号，逐账号显示进度条与结果行，结束给「X 个已签 / Y 个需要你处理」，没有假成功。
- 账号行「签到」「登录」「查余额」「校验登录」均有进行中态与结果文案；409 `CLI_AUTH_MISSING` 提示「服务器上还没登录过 CodeBuddy CLI，先在服务器终端执行 codebuddy 登录，再回来重试。」
- 撤销登录 / 归档账号走确认弹窗，说明后果后才执行。
- 每屏主要操作不超过 3 个；行高 ≥44px（账号行 ≥64px）；键盘可聚焦并有 `focus-visible`。

### 11.6 本轮修正

- 批次签到原先会为「还没到时间（`WAIT_WINDOW`）」和「稍后重试（`RETRY_WAIT`）」空转 45 秒（这两种状态既非终态也未在几十秒内变化，界面一直显示「确认中」）。新增 `isSettledState`（终态 + 这两种等待态），总览、账号、记录、任务抽屉的轮询到这些状态即收口，结果直接显示「还没到时间」等文案；页面 30 秒定时刷新仍会在状态真正变化后更新。

### 11.7 验证

- `npm run build`（vue-tsc + vite build）：通过，`dist/` 已重新生成。
- `npm run test`：6 个测试文件、54 个用例全部通过（新增 `isSettledState`、`sumDecimals`、`todayStatusMeta`、`authorizationModeDisplay` 等用例）。
- 运行态（`VITE_API_MOCK=1`，本机 headless Chromium + CDP，38 项全部通过）：
  - 四页导航为 总览 / 账号 / 记录 / 设置；总览状态条含「今日已签、可领积分合计、异常、下次自动执行」。
  - 全部签到 8 条逐账号结果均在数秒内落到终态（含「还没到时间」），无「确认中」残留。
  - 账号页按平台分组（5 组 / 10 行），仅查询标签 15 个；登录成功后显示「已登录 · 方式：CLI 登录态」与到期时间；`acct-workbuddy-2` 的 409 给出中文原因。
  - 记录页两个 Tab、默认只看需要关注；额度历史显示账号余额、趋势与快照说明。
  - 设置页四组折叠、平台开关只读并说明「未许可只做查询」。
  - 1440 与 390：四页 `scrollWidth ≤ innerWidth`（1440 → 1430/1440；390 → 390/390），无横向溢出；全站无 `<table>`，390 账号行为单列卡片堆叠。
  - 无未捕获异常、无 `console.error`。

### 11.8 本轮未测项

- 未对真实后端发起写操作：真实 CLI 登录态读取、409/401、调度执行仍由后端联调与验收阶段验证。
- 未在真机移动端、Firefox/Safari 上验证；键盘全链路与 axe 无障碍审计沿用验收阶段。
- 本次为前端返工，未修改 `docs/01.md`~`10.md` 等只读需求资料，也未触碰后端目录。

### 11.9 补充（业主追加要求）：恢复独立调度页，账号行三按钮

业主补充：调度必须是独立页面；账号行必须同时有 登录 / 签到 / 查额度 三个按钮。本节记录这次追加改动，前面 11.1–11.8 的验证数据是四页版本的历史记录，最终以本节为准。

页面与导航：
- 路由恢复 `/schedule`（不再跳转 `/settings`），侧栏五项：总览 / 账号 / 调度 / 记录 / 设置。
- 设置页第 1 组由「调度默认」改为「全局运行」，只保留全局时区、全局暂停、记录保留天数与服务状态；账号级时间全部在调度页。

调度页（`ScheduleView.vue`）：
- 每个账号一行，直接显示 时区 / 主时间 / 兜底时间（可空）/ 时间窗开始–结束 / 下次执行时间，以及该行的启用开关。
- 「修改」就地展开表单：时区（带常用时区候选）、主时间、兜底时间、时间窗开始/结束、启用；保存走 `PUT /api/v1/accounts/{id}/schedule`，成功后行内显示「已保存，下次执行 …」，失败显示服务端原因并把字段错误标注到对应输入框。
- 行内开关只改 `enabled`（其余字段沿用当前值），保存失败会拨回原状态，不假装成功。
- 校验规则抽到 `utils/schedule.ts`（HH:MM、时间窗开始<结束且不跨日、兜底不早于主时间），账号页的「签到时间」弹窗复用同一套规则。
- 390 宽下每行的五列信息收成单列卡片，表单也单列；1440 两列/三列展开。

账号行：
- 行内三个按钮固定为 登录 / 签到 / 查额度；查额度走 `POST /api/v1/jobs/balance`，复用 300 秒内快照、任务结果与失败原因提示；「查余额」不再藏在「更多」菜单里（菜单保留查看最近任务、签到时间、校验登录、撤销登录、归档账号）。

验证（本次重跑）：
- `npm run build`：通过，`dist/` 已重建（含 `ScheduleView` 与 `schedule` 辅助 chunk）。
- `npm run test`：7 个测试文件、60 个用例全部通过（新增 `tests/schedule.spec.ts` 6 例）。
- 运行态（`VITE_API_MOCK=1`，headless Chromium + CDP，29 项全部通过）：
  - 侧栏五项导航为 总览|账号|调度|记录|设置。
  - 调度页 10 个账号逐行渲染，行内含 时区/主时间/兜底时间/时间窗/下次执行，10 行都有启用开关。
  - 第一行主时间改 10:20 → 09:15 并保存：行内变为 09:15、下次执行同步为 2026-12-17 09:15，并出现「已保存，下次执行 …」；行内开关停用后显示「已停用」。
  - 账号行实测每行都有 登录/签到/查额度；点「查额度」后返回「使用 300 秒内快照（2026-12-17 00:33），没有新建任务」，说明真实调用了余额任务端点而不是前端假成功。
  - 1440 与 390：五页 `scrollWidth ≤ innerWidth`（1440 → 1430/1440，记录页 1440/1440；390 → 390/390），390 调度行与账号行均为单列堆叠，全站无 `<table>`。
  - 无未捕获异常、无 `console.error`。

未测项与上一轮一致：真实后端的调度写入、CLI 登录态、余额任务未联调；真机移动端与无障碍审计留在验收阶段。
