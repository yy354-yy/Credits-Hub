# 前端改造设计约定（Chronicle / m-shadcn-template）v1 — 冻结，本轮不改

参考项目：https://gitee.com/modenghui/m-shadcn-template.git（模板名 Chronicle，MIT，Next.js 16 + React 19 + shadcn/ui + Tailwind v4）。
**本轮只借它的设计系统、信息架构与交互，不迁移技术栈**：前端仍是 Vue 3.5 + Vite 6 + TS + Pinia，路由/API/store 不动。
（如业主后续要求整体换 Next/React，另开迁移单，不在本轮范围。）

## 0. 参考代码怎么拿

```
$env:GIT_SSL_NO_VERIFY="1"
git -c http.sslBackend=openssl clone --depth 1 https://gitee.com/modenghui/m-shadcn-template.git C:\Users\Administrator\AppData\Local\Temp\ref-chronicle
```

重点读：`app/globals.css`（主题令牌）、`kit/kit.css`、`kit/shell/*`、`components/ui/*`、`features/shell/chronicle-shell.tsx`、`app/(shell)/*/page.tsx`、`app/(auth)/sign-in-3/page.tsx`、`kit/data-table/*`、`kit/widgets/*`。
只读参考，不复制品牌文案，不引入模板里的示例数据。

## 1. 视觉基调（必须一致）

- 中性色用 slate 冷灰，单一主色 cobalt；明暗双主题，默认跟随系统，可手动切换。
- 表面：页面 canvas 略暗于卡片，卡片近白（暗色主题下卡片比背景亮一档），发丝线 1px 边框 + 极轻投影（`--surface-shadow`），圆角 10px（`--radius: 0.625rem` 体系）。
- 字：无衬线（Inter / system-ui / "Noto Sans SC" 回退），数字与 ID 用等宽（`ui-monospace`）；标题字重 600，正文 14px，辅助 12–13px。
- 动效短（120–180ms ease-out），只做 hover/press/展开，不做大面积位移。
- 图表配色 `--chart-1..5`，主序列 = 主色。

## 2. 令牌（硬约束）

1. 以模板 `app/globals.css` 的 `:root` / `.dark` oklch 值为准，落到 `src/styles/tokens.css`。
2. **必须保留现有全部旧变量名**（`--bg --sidebar --topbar --surface --surface-raised --surface-hover --surface-subtle --border --border-hover --text --text-secondary --muted --accent --action --action-hover --accent-soft --success --success-soft --warning --warning-soft --danger --danger-soft --info --radius-sm/md/lg --sidebar-width --topbar-h --gap-* --shadow-card --shadow-float --font --motion* --tone-* --overlay --scrollbar`），值改成 Chronicle 体系；旧名只作别名，禁止删除。全站组件与 95 个用例依赖它们。
3. 新增 shadcn 语义名：`--background --foreground --card --card-foreground --popover --popover-foreground --primary --primary-foreground --secondary --secondary-foreground --accent-foreground --destructive --destructive-foreground --ring --input --chart-1..5 --chart-lead --sidebar --sidebar-foreground --sidebar-primary --sidebar-accent --sidebar-accent-foreground --sidebar-border --sidebar-ring --success --success-foreground --warning --warning-foreground --info --info-foreground --surface-shadow --surface-shadow-raised --page`。
4. 明色 `[data-theme='light']`、暗色 `[data-theme='dark']` 两套都要齐；不用 Tailwind（不新增构建依赖）。

## 3. 外壳（Shell）

- 左侧栏 232px，折叠后 60px 图标栏（hover 有 tooltip）；移动端 <768 变抽屉 + 遮罩。
- 侧栏顶部：品牌 + 工作区/平台切换位；中部：分组导航（工作台 / 网关 / 系统），当前项左缘 3px 主色条 + 主色文字 + `--sidebar-accent` 底；底部：用户菜单（头像首字母、角色、退出登录）。
- 顶栏 64px：左侧折叠按钮 + 面包屑（沿用 router meta.breadcrumb）；右侧：搜索按钮（点击/⌘K 打开命令面板，含页面跳转 + 账号搜索）、主题切换（明/暗/系统）、用户菜单。
- 内容区：`main` 内边距 24/28px，`max-width: 1400px` 居中；页面间滚动位置保持现状行为。
- 键盘：⌘K/Ctrl+K 开命令面板，Esc 关；Tab 焦点可见（`--ring` 2px）；保留 skip-link。

## 4. 页面模式

统一用 `PageHeader`（标题 + 一行描述 + 右侧主操作）+ 内容块，块间 16–24px。

- 总览：4 个统计卡（数字 + 说明 + 迷你趋势）→ 主图表卡（近 7/30 天额度变化，纯 SVG 折线/柱，不引图表库）→「需要关注」列表卡 → 最近任务表。
- 列表页（账号/任务/记录/网关日志/用户）：工具栏（搜索框、状态 chips 筛选、保存视图、列显隐菜单、刷新、导出 CSV）→ 表头 12px 大写字距、行高 44px、hover 行底色、状态用 Badge（成功/警告/危险/中性）→ 分页 → 行内操作收进「⋯」菜单。空态/错误态/骨架屏沿用现有组件改造。
- 详情页（供应商详情、账号抽屉）：两栏（主内容 + 右侧元信息卡），标签页切换，危险操作单独红区二次确认。
- 设置：左侧二级导航（外观/账号安全/通知/连接/团队仅管理员），右侧表单卡片；外观页含主题与密度切换。
- 登录：左右分栏（左品牌介绍 + 右登录卡），与模板 sign-in-3 同构；保留现有登录方式（密码 / 设备码 / 短信 / PAT / 导入）与全部逻辑。

## 5. 红线

- 不改后端、不改 `CONTRACT.md`、不改 `docs/01.md`–`10.md`、不改 `frontend/tests/**` 语义。
- 不新增 npm 依赖（不引 Tailwind/Recharts/lucide-vue）；图标用现有 `AppIcon` 或内联 SVG。
- 不写 mock 数据、不硬编码业务数字；不把品牌名写成 Chronicle。
- 只按派单的文件清单写；需要改别人文件时停下写进 REPORT。

## 6. 验收（集成方执行）

1. `cd frontend; npm run build` 通过（vue-tsc 无错 + vite build）。
2. `npx vitest run` 全绿（当前 95 个用例不得减少）。
3. `grep -rn "mock" src/` 无新增。
4. 明/暗两套主题在 1440 / 1024 / 768 下无横向滚动、无遮挡；⌘K 与 Esc 可用；Tab 焦点可见。
5. 每页保留原有全部功能入口，不丢按钮、不丢字段。
