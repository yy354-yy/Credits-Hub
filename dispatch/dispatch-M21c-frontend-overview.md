# M21 前端2：首页总览显示 bug、计算口径与交互优化

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`frontend/src/views/OverviewView.vue`、`frontend/src/components/overview/**`、`frontend/src/styles/**`、`frontend/REPORT-M21-Overview.md`。
**不要改** `frontend/src/api/**`、`components/accounts/**`、`components/providers/**`（额度前端 正在改这些）。需要的接口字段变更写进报告并消息总控。
不改后端/qa/docs/根文档；不装新依赖。

## 背景

业主原话：「首页总览的计算逻辑还有显示 bug 之类的都审计一遍，前端交互优化之类的都要做」。你不要只看代码——**用真实数据跑起来看**（后端 8080 已在跑，admin/password123；只读请求可以自己发，禁止改数据、禁止重启服务）。

## 要审计并修复

1. **计算口径**：总账号数是否含归档/停用；「已签到 x/y」的分母到底该是全部启用账号还是今日可签到账号；成功率除零；跨时区账号的「今天」边界（默认 Asia/Shanghai）；余额合计是否含未接入平台/过期快照。
2. **显示 bug**：数字千分位、负数、null/undefined 渲成空白或 `NaN`、时间格式（相对时间 vs 绝对时间）、超长账号名截断、余额 0 与「未获取」混为一谈。
3. **状态一致性**：任务刚完成时首页是否自动刷新；失败任务会不会被算进「今日已签到」；缓存命中时是否显示陈旧时间提示。
4. **空态/加载态/错误态**：无账号、无任务、接口 401/500 时不能白屏；有重试入口。
5. **交互优化**：按钮请求期间禁用、点击后有即时反馈、刷新不整页闪烁、窄屏 375/768 无横向滚动、键盘可达（Tab/Enter/Esc）。

## 交付

- 每个问题记一条：现象 / 根因（文件:行）/ 修复 / 验证方式。
- `frontend/REPORT-M21-Overview.md` 写这份清单和前后对比。
- 自己跑 `npm run build` 与 `npx vitest run`，数字写进报告；新增逻辑要有测试。
- 与额度前端共用组件时，先消息总控确认归属，不要双写。

## 回报

报告路径、build/vitest 数字、发现但你改不了（需要后端/API 改）的问题清单及建议。
