# EVIDENCE｜前端 Chronicle 改造（F1 + F2）集成验证

- 日期：2026-12-18 17:2x–17:45（+08:00）
- 执行：额度总控（集成与验收）
- 范围：`D:\AI-Credits-Hub\frontend`（Vue 3.5 + Vite 6 + TS + Pinia 保持不变；只借模板的设计语言、外壳与页面范式）
- 参考模板：`https://gitee.com/modenghui/m-shadcn-template.git`（"Chronicle"，MIT；Next.js/React 未引入，避免换栈与新增依赖）
- 冻结设计：`dispatch/DESIGN-chronicle-frontend.md`

## 1. 结论

| 项 | 结果 | 证据 |
|---|---|---|
| 构建 | **PASS**：`npm run build` = `vue-tsc --noEmit && vite build`，`✓ built in 1.45s` | 本地实跑（见 §2） |
| 单测 | **PASS**：`npx vitest run` → **17 文件 / 164 用例全绿** | 本地实跑（见 §2） |
| 14 条路由渲染 | **PASS**：全部出页、h1 正确、无空白/无「加载失败」 | §3 表格 |
| 1440 / 1024 / 768 断点 | **PASS**：`document.documentElement.scrollWidth === innerWidth` 全部成立（无文档级横向溢出） | §3 |
| 明暗双主题 | **PASS**：深色切换生效（`data-theme=dark`、`--primary` oklch(.67 .16 262)、body 背景 oklch(0.165 0.016 264)），刷新后保持（`hub.theme=dark`） | §4 |
| ⌘K 命令面板 | **PASS**：Ctrl+K 打开、输入 `mini` 命中账号「yy MiniMax Code CN」、Esc 关闭 | §4 |
| 侧栏折叠 / 移动抽屉 | **PASS**：767px 以下抽屉默认移出（nav x=-264），点「打开导航」滑入（x=12 + scrim），Esc 关闭且 body 滚动恢复 | §4 |
| 账号页筛选/搜索 | **PASS**：状态 chip 写 URL（`?auth=VALID`）、搜索写 `?q=qoder` 且收窄为 1 行 | §4 |
| 任务抽屉（记录页） | **PASS**：点行打开右侧 Sheet，标题「13343140630 · 签到」，含阶段时间线 | §4 |
| 供应商详情 | **PASS**：`/providers/minimax_cn` 四 Tab（账号列表/额度明细/执行记录/平台接入说明）+ 危险操作区存在 | §3 |
| 控制台/网络 | **PASS（就本轮导航而言）**：console entries 空；网络 300 条内仅 200/304，无 4xx/5xx（1 条启动期 `/health/ready` 503，非页面请求） | §5 |
| 视觉像素级 | **未测**：执行模型不支持读图，未做截图比对；只做了 DOM 结构与几何断言 | — |
| 真实平台操作 | **未测（有意）**：验证实例 `HUB_LIVE_ENABLED=false`、`HUB_SCHEDULER_ENABLED=false`，未点校验/签到/保存 | — |

## 2. 命令输出（关键行）

```
> vue-tsc --noEmit -p tsconfig.app.json && vite build
✓ built in 1.45s

Test Files  17 passed (17)
     Tests  164 passed (164)
  Duration  661ms
```

另：`src/` 内 `mock` 关键字命中 **0**；`package.json` 无 next/react/shadcn 依赖（确认未换栈）。

## 3. 路由 × 断点走查（结构断言）

验证方式：独立实例 `127.0.0.1:8090`（数据库为 live 库的**副本**，详见 §6），Orca 内嵌浏览器逐个 `goto` 后执行
`JSON.stringify({p,sw:documentElement.scrollWidth,iw:innerWidth,h1,buttons})`。

1440×900：

| 路径 | h1 | scrollWidth/innerWidth | 溢出 | 可见按钮数 |
|---|---|---|---|---|
| `/` | 总览 | 1440/1440 | 否 | 16 |
| `/providers` | 供应商 | 1440/1440 | 否 | 12 |
| `/accounts` | 账号管理 | 1440/1440 | 否 | 60 |
| `/runs` | 记录 | 1440/1440 | 否 | 19 |
| `/schedule` | 签到配置 | 1440/1440 | 否 | 17 |
| `/gateway` | API 网关 | 1440/1440 | 否 | 19 |
| `/gateway/logs` | 调用记录 | 1440/1440 | 否 | 20 |
| `/gateway/stats` | 调用统计 | 1440/1440 | 否 | 18 |
| `/gateway/zm-stats` | ZM 调用统计 | 1440/1440 | 否 | 21 |
| `/gateway/guide` | 接入指南 | 1430/1440 | 否 | 25 |
| `/users` | 用户管理 | 1440/1440 | 否 | 22 |
| `/settings` | 设置 | 1440/1440 | 否 | 28 |
| `/providers/minimax_cn` | MiniMax Code CN | 1440/1440 | 否 | — |
| `/records` | 记录（按契约重定向 `/runs`） | 1440/1440 | 否 | 19 |

1024×800 / 768×900：上表 10 条主路由（`/`、`/providers`、`/accounts`、`/runs`、`/schedule`、`/gateway`、`/gateway/logs`、`/gateway/stats`、`/users`、`/settings`）全部 `scrollWidth === innerWidth`，**0 条溢出**（深色主题下同样复测）。

> 768px 为内联侧栏（断点 `max-width:767px` 才切抽屉），390×844 复测抽屉：关闭态 nav `x=-264`、打开态 `x=12` 且出现 scrim、Esc 关闭后 `body.overflow=visible`、`scrollWidth===390`。

## 4. 交互实测

- **主题**：菜单「切换主题，当前 浅色主题」→ 选「深色」→ `data-theme=dark`，`--primary` 从 `oklch(.515 .19 263)` 变 `oklch(.67 .16 262)`，`localStorage['hub.theme']='dark'`；`reload` 后仍为 dark。
- **⌘K**：`Control+k` → combobox「搜索页面或账号…」+ listbox；输入 `mini` → option「yy MiniMax Code CN」；Esc 关闭。
- **账号页**：状态 chips 6 枚；点「已授权」→ `?auth=VALID` 且 chip 高亮；搜索框输入 `qoder` → `?auth=VALID&q=qoder`、列表 5 行 → 1 行。
- **记录页**：点「查看任务：13343140630 签到」→ 右侧 Sheet，标题「13343140630 · 签到」，页面含阶段时间线；分页「第 1 / 1 页 · 1–3 / 共 3 条」。
- **供应商**：目录 18 个平台卡片，卡片链接带状态文案（已绑定/已接入/尚未接入）与今日签到比；详情页四 Tab 正常切换（点击后 URL 保持 `/providers/minimax_cn`）。
- **设置页**：左侧分组导航 8 组（外观 / 运行 / 通知 / 平台与连接 / 账号安全 / 团队 / 关于 / 危险操作）、主题与密度即时生效、侧栏折叠开关存在。
- **用户管理**：2 行（admin/tester），含角色文案。

## 5. 控制台与网络

- `orca console --page … --limit 60` → `entries: []`（本轮导航未捕获任何 console 错误）。
- `orca network --page … --limit 300` → `200=177, 304=22, 503=1`；唯一 5xx 是启动瞬间的 `/health/ready`（非页面发起的请求，实例就绪后复测 200）。

## 6. 过程中发现并修复的缺陷

| # | 现象 | 根因 | 处置 |
|---|---|---|---|
| 1 | 账号页授权状态 chips 只显示「已」「未」，语义不明 | `AccountsView.vue` 模板对 label 做了 `replace('授权','')` | 已改为只压「登录」「已解除授权」：现显示 **全部 / 已授权 / 未授权 / 已过期 / 已解除 / 待校验**；重建后实测通过 |

其余 F1/F2 报告中已知风险保留原口径：总览额度图按最近任务 reward 汇总（后端无聚合历史接口，卡片已标注）；记录页分页为前端分页（后端单次上限 100）。

## 7. 验证环境与清理

- 为避免改动线上管理员口令，验证用**数据库副本**：`data/hub.db` → `%TEMP%\hubverify\hub.db`（sqlite backup），仅在副本上 `cli set-password`，并清 `instance_lock`。
- 独立实例：`127.0.0.1:8090`，`HUB_DB_PATH` 指向副本、`HUB_STATIC_DIR=frontend\dist`、`HUB_LIVE_ENABLED=false`、`HUB_SCHEDULER_ENABLED=false`。
- 清理：实例已停止、副本目录已删除、浏览器标签已关闭；线上 `127.0.0.1:8080` 未重启、未改口令，`/health/ready` = 200。
- 线上 8080 经静态目录直接提供 `frontend/dist`，本次重建后已生效（`/login` 返回 `assets/index-Civ91A_P.js`，与 `dist/assets/index-Civ91A_P.js` 一致）。

## 8. 未测清单（不得当作已通过）

1. 像素级视觉回归（无读图能力，未做截图比对；`qa/screenshots/` 无本轮新图）。
2. 真实平台动作（校验、签到、余额、登录授权）与任何写操作保存。
3. Firefox / Safari / 真机浏览器；Orca 内嵌 Chromium 之外的引擎未测。
4. 键盘全链路可达性（仅测 Esc / Ctrl+K）；屏幕阅读器未测。
5. `qa/REGRESSION-chronicle-frontend.md` 中 183 条只执行了上文列出的 P0 子集，剩余条目仍为「待验证」。

## 9. 独立验收（额度验收 worker）与返工

`qa/ACCEPT-chronicle-frontend.md`（额度验收，2026-12-18 17:5x）：**6/6 重点面 PASS**，并报出 1 个缺陷：

| 缺陷 | 复现 | 根因 | 处置 |
|---|---|---|---|
| 未登录直开受保护深链偶发丢 `?redirect`（6 次试验 2 次），登录后落总览而非原页面 | 清空 Cookie → 直接打开 `/accounts` → 有时 URL 变 `/login`（无 redirect） | `main.ts` 的 401 处理器 `router.replace({name:'login'})` 不带 redirect，与 `router/index.ts` 守卫的 `{name:'login', query:{redirect}}` 竞态，后到者覆盖 | 已修：401 处理器统一补 `redirect`，取当前已解析路由 `fullPath`，未解析时退回 `window.location`；并且不再对 `/login` 自身重复跳转 |

**返工后实测（独立实例 8091 + 数据库副本，重建 dist）**

- 清空 Cookie 直开 `/accounts`，**6/6 次** URL 都是 `/login?redirect=/accounts`（修前 2/6 丢失）。
- 在该页登录（副本里临时口令）后**落到 `/accounts`，h1「账号管理」**，不再回总览。
- 重建后 `npm run build` 通过、`vitest` 17 文件 / 164 用例仍全绿。
- 清理：8091 已停、副本目录已删、浏览器标签已关；线上 8080 未重启。

