# 派单｜阶段 B：M3 六页控制台（Vue3 + TS + Vite，珍珠黑）

你是额度前端。任务来自额度总控（ACH-01 正式开工）。

## 先读（按序）
1. `C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub/CONTRACT.md` —— 冻结接口（字段名、枚举、状态码、轮询约定）。
2. `.../docs/03.md`（页面与流程）、`07.md`（视觉与组件规范，逐条落实）、`09.md` T24、`10.md`（克制、不假数据）。
3. `.../BANLIST.md`（若尚未出现，按 CONTRACT §8）。

## 绝对路径与写入边界
- 项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
- 你只能写：`frontend/**`（含 `frontend/src/**`、`frontend/tests/**`、`package.json`、`vite.config.ts` 等）。
- 不得写：`docs/`、`backend/`、`tests/`（后端测试树）、`qa/`、`deploy/`、`CONTRACT.md`、`README.md`、`PROGRESS.md`、`EVIDENCE-M0.md`、`BANLIST.md`。
- 不碰后端代码；接口疑问先发消息给总控（或直接按 CONTRACT，禁自造字段）。不 git、不部署、不联网拉字体/图标/CDN。
- 沙箱拒绝写项目目录时用一次提权继续，不要写到自己 home 交差。

## 技术约束
- Vue 3 + TypeScript + Vite；Pinia + Vue Router；原生 `fetch` 封装（`credentials:"include"`、CSRF 头、401 跳登录、AbortController）；`npm` 依赖钉版本并提交 `package-lock.json`。禁止 `v-html`。
- 无网络字体/图标库：图标用内联 SVG（自建 `components/icons`），字体走系统栈 `Inter,"Noto Sans SC","Microsoft YaHei",system-ui`。
- 开发代理：`/api`、`/health` → `http://127.0.0.1:8080`（`vite.config.ts`）。
- 主题：暗色默认 + 浅色切换，`data-theme`，CSS 变量严格用 07 §3 的变量表；localStorage 只存主题/侧栏折叠。
- 运动 120–180ms；`prefers-reduced-motion` 禁用；焦点可见；状态不只靠颜色（图标+文字）。

## 必须交付（六页）
1. `/login`：登录表单、错误统一提示、加载态；登录后取 session 存 store。
2. `/` 总览：`StatStrip` 四项（覆盖平台、今日已确认签到、待处理、下一次执行）；每平台余额卡（单位分开、`—` 表示未知、stale 灰显+时间、模拟标签）；最近执行列表；待处理卡（带跳转/操作）；错误卡入口；`DriftBanner`。
3. `/accounts`：平台卡片（地区/许可/授权方式/能力/live 开关禁用并说明原因）、账号列表（脱敏主体、auth_status、eligibility、启停）、新建账号、模拟授权（`MOCK_TOKEN` 对话框，一次性输入不回显）、撤销授权、归档删除二次确认、单账号「立即签到 / 查余额 / 校验」。
4. `/balances`：按账号余额、额度包到期（真实 `expires_at` 排序，无日期标未知）、历史快照表/趋势（不跨单位）、最后查询时间与可信度、stale 提示。
5. `/schedule`：账号时间窗编辑（时区/主时间/兜底/窗口/启用）、下次执行时间预览、422 校验错误就地显示、全局暂停开关。
6. `/runs`：`RunTable`（日期/平台/状态筛选、分页 cursor、脱敏列）+ `TaskDrawer`（2s 轮询、阶段时间线、错误解释、trace_id 复制；页面隐藏停止轮询）；`/jobs/{id}/cancel` 语义正确（409 不显示成功）。
7. `/settings`：时区、暂停、保留天数、通知模式与测试通知（未配置 409 显示"未配置"）、服务状态（`/health/ready`）、模拟/真实模式与平台许可清单（真实开关只读并写明"未获许可，仅模拟"）、退出登录。
8. 通用：加载 skeleton、空状态、错误重试、无权限、无资格、余额未知、过期快照各有独立处理；移动端 ≤767 抽屉侧栏、单列卡片、表格横滚；1920/1440/1024/390 无溢出遮挡。
9. 测试：Vitest 覆盖状态映射、CSRF/401 处理、金额 null 显示、轮询停止逻辑；`npm run build` 与 `npm run test` 全绿。
10. `frontend/REPORT.md`：页面清单、实际运行命令与输出摘要、未测项（如真实浏览器 E2E 由验收做）、风险。

## 联调口径
- 后端未就位时可用 `VITE_API_MOCK=1` 的本地 mock（数据必须与 CONTRACT 一致、标"模拟"），但**最终交付默认走真实 `/api/v1`**；不要用假成功糊 UI。
- 后端 `POST /jobs/*` 返回 202，不得立刻 toast 成功；轮询到终态再给结论。
- CONTRACT 里 `LIVE` 永远 409：UI 必须显示"未获许可，仅模拟"，不得暗示可自动签到真实平台。

## 节奏
- 先交骨架+总览+账号页，发短进度给总控；再补额度/调度/运行记录/设置，最后完整报告。
- 只向额度总控回报，不向其他 bot 派单。
