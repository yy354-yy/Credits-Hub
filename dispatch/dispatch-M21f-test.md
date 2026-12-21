# M21 测试：新供应商与首页改版的端到端回归

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
边界：只写 `qa/**`（`qa/REPORT-M21.md`、`qa/m21/**`、截图）。不改 backend/frontend/docs，不改数据库，不重启 8080。只向额度总控回报。

## 背景

后端在接 TRAE CN / Qoder CN / MiniMax Code，前端在改登录界面与首页总览。你负责**在他们交付后**跑一轮可复现的端到端回归，并在一开始就把测试矩阵建好（可以先写矩阵，不用等）。

## 测试矩阵（先建，写进 qa/m21/MATRIX.md）

1. **登录**：WorkBuddy 扫码仍可用（不真扫，验通道与错误态）；TRAE 设备码（无真实凭据 → 应给出验证码或明确失败，不得假成功）；Qoder PAT（错误 PAT 必须 FAILED 且原因是人话）；MiniMax IMPORT（非法 JSON 必须 FAILED）。
2. **签到/余额**：真实账号（YY-微信、19310270029）签到与余额；未接入平台按钮禁用或 422；连点不重复建任务；缓存命中提示。
3. **首页总览**：数字与 `/api/v1/summary` 一致；空态/加载态/错误态；窄屏 375/768/1280/1920 不横向滚动。
4. **可靠性**：任务创建到 RUNNING < 2s（刚修的及时执行）、失败任务有原因、刷新不丢状态。
5. **无 mock**：全仓检索为空；任何失败不能显示编造余额。

## 执行

- 后端 `cd backend && python -m pytest -q`；前端 `cd frontend && npm run build && npx vitest run`。
- 浏览器用 CDP/Playwright，四尺寸截图存 `qa/m21/`，注明每张对应断言。
- 结果只写你实际跑出来的；跑不了的（无真实凭据、无 Docker）标「未测 + 原因」，不许估。

## 交付

`qa/REPORT-M21.md`：矩阵逐项 PASS/FAIL/未测 + 证据路径 + 失败项的复现命令。FAIL 要能指到具体文件/接口。

## 回报

报告路径 + 通过/失败/未测数字 + 最严重的 3 个失败。
