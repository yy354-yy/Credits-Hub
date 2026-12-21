# ACCEPT｜前端 Chronicle 改造独立验收（F1 + F2）

- 日期：2026-12-18 17:44–17:54（+08:00）
- 执行：额度验收（独立复核，非改造方；不改代码、不改根文档、不动线上数据）
- 环境：**线上实例** `http://127.0.0.1:8080`（本机 live 库），Orca 内嵌 Chromium；账号 `admin`（`README.md` §5，本机库）
- 证据来源：Orca 内嵌浏览器实跑（`tab create` / `goto` / `snapshot` / `eval` / `exec` / `viewport` / `console` / `network`），断言原文见下
- 读过的材料：`EVIDENCE-frontend-chronicle.md`、`qa/REGRESSION-chronicle-frontend.md`（183 条）、`src/router/index.ts`、`src/main.ts`、`src/views/LoginView.vue`、`src/stores/session.ts`、`src/api/client.ts`
- 边界：**未点**任何会触发真实平台的按钮（签到、校验、查余额、保存设置、删除、解除授权）；只读接口由页面自然加载

## 1. 结论表

| # | 复核项 | 结论 | 证据（实跑） |
|---|---|---|---|
| 1 | 登录页 + 路由守卫 | **PASS**（含 1 处缺陷，见 D1） | 未登录 `goto /accounts` → `location.href = http://127.0.0.1:8080/login`，`h1=登录管理控制台`，`nav[aria-label=页面导航]` 不存在；`goto /runs` → `http://127.0.0.1:8080/login?redirect=/runs`；已登录访问 `/login` → 落到 `/`；`admin/password123` 提交后 `path=/accounts`（带 redirect 时正确回深链），无 redirect 时 `path=/`、`h1=总览` |
| 2 | 明暗双主题 | **PASS** | 菜单「切换主题，当前 浅色主题」→ 选「深色」后 `data-theme=dark`、`localStorage['hub.theme']='dark'`、`body` 背景 `oklch(0.165 0.016 264)`、`--primary=oklch(.67 .16 262)`；`reload` 后仍 `data-theme=dark`；点「退出登录」到 `/login` 仍 `dark`；重新登录后 `/` 仍 `dark`、`stored=dark` |
| 3 | ⌘K 命令面板 | **PASS** | `exec press Control+k` → `.palette__input` 存在且 `visible:true`、`focused:true`；输入 `mini` → `[role=option]` 仅剩 `yy_MiniMax Code CN`；`keypress Escape` 后 `.palette__input` 已从 DOM 移除（`exists:false`） |
| 4 | 账号页 | **PASS** | 6 枚 chip 文本严格为 `["全部","已授权","未授权","已过期","已解除","待校验"]`；搜索 `qoder` → `?q=qoder`、表格行 `5 → 1`；点「已授权」→ `?auth=VALID&q=qoder`、`aria-pressed=true`、行仍为 1；首行四个入口齐全：`查看结果 / 余额 / 签到 / 重新授权`（另有 `更多操作`） |
| 5 | 记录页抽屉 + 分页 | **PASS**（多页分页未测，见 §3） | 点「查看任务：13343140630 签到」→ 右侧 Sheet，标题 `13343140630 · 签到`，含「阶段时间线」（GATE / DONE / 第 1 次 / 2026-12-17 18:23 → 18:23 / 授权无效 / AUTH_REQUIRED）与「基本信息」（平台 MiniMax Code CN、账号 13343140630、业务日期、创建/完成时间、尝试次数 1、耗时 0 ms、`trace_id=job-a8af8356184c43978f7bef170f80e9fb`）；抽屉另有 结果/奖励/余额/证据来源 LIVE/契约版本 internal-v1/观测时间；分页文案原文 `上一页 第 1 / 1 页 · 1–3 / 共 3 条 下一页`，`上一页`/`下一页` 均 `disabled` |
| 6 | 1440 / 1024 / 768 / 390 宽度 | **PASS** | 两页（`/runs`、`/accounts`）× 四宽度，`document.documentElement.scrollWidth === innerWidth` 全部成立（1440/1440、1024/1024、768/768、390/390）；`main.getBoundingClientRect().left === aside.right`（1440/1024/768：232 = 232；390 抽屉关闭时 `aside=[-276,0]`、`main=[0,390]`，无重叠、无 scrim）；390 抽屉打开 `aside.left=0`、`scrim=true`、打开态 `scrollWidth` 仍 390；`Esc` 后 `scrim=false`、`aside.transform=matrix(1,0,0,1,-276,0)`、`body.overflow=visible` |

补充观测：本轮导航 `orca console` → `entries: []`；登录后页面请求全为 200（网络日志尾部依次 `/api/v1/accounts?limit=100`、5 次 `/authorization/status`、`/balances`、`/jobs`、5 次 `/schedule`，均 200）。仅有的 401 全部出现在「已退出登录」阶段（`/auth/session`、`/settings`、`/platforms`），属预期。线上静态资源 `/assets/index-Civ91A_P.js` 与 `frontend/dist`（构建于 17:45）一致。

## 2. 发现的缺陷

### D1（建议交付前修）未登录深链跳转偶发丢失 `redirect` 参数 —— 对应回归项 SH-15 的边界

- 现象：未登录直接打开受保护路由，**不一定**带 `?redirect=`；不带时登录成功落到 `/`（总览），原深链与 query 全部丢失。
- 复现步骤：
  1. 登录状态下点侧栏「退出登录」→ 落在 `/login`；
  2. 在地址栏直开 `http://127.0.0.1:8080/runs` 或 `/accounts`（整页加载，非 SPA 内跳）；
  3. 读 `location.href`。
- 实测：6 次试验中 4 次得到 `/login?redirect=/runs|/accounts|/gateway`，**2 次得到 `/login`（无 redirect）**；同一 URL 两种结果交替出现（`/runs → /login`、`/accounts → /login?redirect=/accounts` 与 `runs → /login?redirect=/runs`、`/accounts → /login` 均出现过），可重复。
- 定位（读源码）：
  - `frontend/src/main.ts:21-27`：`onUnauthorized(() => { session.clear(); session.checked = true; if (...) void router.replace({ name: 'login' }) })` —— **不带 redirect**；
  - `frontend/src/api/client.ts:114-117`：401 时先调 `unauthorizedHandler?.()` 再抛错；
  - `frontend/src/router/index.ts:159-164`：守卫在 `ensureSession()` 返回后才 `return { name: 'login', query: { redirect: to.fullPath } }`。
  - 两者竞态：401 处理器先 `replace` 到无参 `/login`，守卫随后返回带参地址，谁最后落地取决于时序。
- 影响：低—中。守卫本身有效（不会泄漏受保护页面），但「登录后回原深链并保留 query」这一条（SH-15）不稳定；会话过期被踢出时同样会丢当前位置。
- 建议：`main.ts` 的 unauthorized 处理器改为带当前路由：`router.replace({ name: 'login', query: { redirect: router.currentRoute.value.fullPath } })`，或在守卫里以 `to.fullPath` 为准并在 `afterEach` 校正。

## 3. 未测项（不得当作已通过）

1. `qa/REGRESSION-chronicle-frontend.md` 183 条中本轮只复核了 6 个重点面（覆盖约 SH-06/07/09/15、AC-02/03、RC-04、SH-18/AC-21 的窄幅断言），其余条目仍为「待验证」。该清单的快照是 2026-12-18 16:38（交付前），§0.2 里「F1/F2 未交付」的状态描述已过期，需按交付后代码重跑。
2. 记录页**多页分页**：本机库只有 3 条记录，只能验证单页文案与按钮禁用；`第 N 页 / 共 N 条` 是否为后端真实总数、超过 100 条（`getJobs` 单次上限）时是否误导，未验证（RC-03 / AC-01）。
3. 真实平台动作：签到、校验登录、查余额、保存设置、删除、解除授权 —— 按任务要求**故意未点**，只确认入口存在。
4. 像素级视觉与对比度：未做截图比对（本轮只做 DOM / 几何 / 计算样式断言），未逐页核对明暗两套令牌的对比度。
5. 键盘全链路可达性（Tab 顺序、焦点陷阱、focus ring）、屏幕阅读器、200% 缩放 —— 只测了 `Ctrl+K` / `Esc`。
6. 其他浏览器引擎（Firefox/Safari）与真机 —— 只测 Orca 内嵌 Chromium。
7. 普通用户视角（`tester` 账号）的侧栏显隐与 `/users`、`/gateway/zm-stats` 重定向（SH-02 / SH-16）未用普通用户登录验证。
8. 空库 / 接口 500 / 慢网 / 无匹配等异常态（OV-11、AC-20、PC-10）未构造夹具。

## 4. 风险

1. **D1 竞态类风险**：401 处理器与路由守卫各写一次跳转，除深链参数外，也可能在并发 401（账号页一次加载 5 个 `/authorization/status`）时产生多余导航；建议统一由一处负责跳登录。
2. **线上验收=真实库**：本轮虽未点写操作，但页面加载会调用 `/authorization/status`、`/schedule` 等读接口；后续回归建议继续用库副本或 `HUB_LIVE_ENABLED=false` 的实例，避免误触。
3. **清单与交付错位**：EVIDENCE 的 P0 子集、REGRESSION 的 183 条都基于交付前快照，184 条数字不能直接当交付结论；需要一轮「交付后重跑」把结论从「待验证」改判。
4. **分页口径**：记录页/账号页把「本页统计」表述为「共 N 条」时，若后端只返回最近 100 条，会读成全量；交付前应补一条多页数据验证（RC-03）。
5. 主题持久化只验证了 `light→dark→刷新→退出→重登` 单向链路；`system` 模式跟随系统（SH-08）与首屏无白闪（SH-07）未验证。

## 5. 总评

**可以交付**：本轮 6 个重点面 6/6 PASS，均有线上 8080 的可复现断言；`EVIDENCE-frontend-chronicle.md` 所述 build / vitest / 14 路由 / 双主题 / ⌘K / 移动抽屉 / 账号筛选 / 任务抽屉在本轮复核中未发现反例。

**必须返工的项**：仅 D1（未登录深链偶发丢 `redirect`，`main.ts:21-27` 与 `router/index.ts:162-163` 竞态），属低—中风险、改动面很小，建议交付前修掉并回归 SH-15。

**建议补验**：记录页多页分页口径（RC-03）、普通用户权限显隐（SH-16）、`system` 主题跟随（SH-08）；随后按交付后代码重跑 183 条清单，把「待验证」逐条改判。
