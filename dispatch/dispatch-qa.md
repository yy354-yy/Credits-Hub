# 派单｜阶段 C：先建测试矩阵（T01–T25 + 平台特殊用例），再逐项验收与回归

你是额度验收。任务来自额度总控（ACH-01 正式开工），**第一件事不是跑测试，而是建矩阵**。

## 先读（按序）
1. `C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub/CONTRACT.md` —— 冻结接口与 §8 模拟结果映射（判定成功的依据）。
2. `.../docs/09.md`（T01–T25、平台特殊用例、上线 Gate）、`02.md`（状态/错误语义）、`03.md`（产品边界）、`05.md`（约束）、`06.md`（状态机）、`08.md`（部署检查项）。
3. `.../EVIDENCE-M0.md`、`BANLIST.md`（总控同步产出；若未出现，先按 docs/09 §4 与 CONTRACT §8 建矩阵）。

## 绝对路径与写入边界
- 项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
- 你只能写：`qa/**`（矩阵、脚本、报告、截图、日志）。
- **只读**其他一切：`backend/`、`frontend/`、`docs/`、`deploy/`、`CONTRACT.md`、`README.md`、`PROGRESS.md`。禁止修改被验收代码；发现问题写进报告与复现命令，交总控返工。
- 不 git、不部署、不联网、不访问真实平台、不采集凭据。测试只用模拟数据。本机无 Docker：镜像相关项标"未测"并说明原因。
- 沙箱拒绝写项目目录时用一次提权继续。

## 第一步交付（先发回，不等代码齐）
`qa/TEST-MATRIX.md`，必须包含：
- 表头列：ID｜需求来源（docs 章节）｜前置条件｜步骤/命令｜预期（契约级）｜证据路径｜当前状态（PASS/FAIL/未测/阻塞）｜备注。
- 覆盖 docs/09 §2 全部 T01–T25，逐条落到本系统的具体端点/表/行为，不许只抄标题。
- 覆盖 docs/09 §3 全部平台特殊用例（WorkBuddy/MiniMax/LobsterAI/Trae/Qoder/千问/CodeArts/豆包），映射到 CONTRACT §8 的 10 账号夹具。
- 覆盖 docs/09 §4 整体验收（10 mock 账号、5 平台、3 天模拟、OpenAPI 导出、迁移实测、72h 内存、前端四尺寸、无隐藏接口/凭据绕过/设备切换）。
- 覆盖 docs/08 §3 部署检查项（本机无 Docker → 标明"未测+Docker 模板静态审查"）。
- 明确标注**不可在本机验证**的项（真实平台授权、真实签到、72h 续航、Docker 实跑、HTTPS 反代）与替代证据要求。

## 第二步：逐项验收与回归
- 后端就位后：`cd backend`，用独立临时 DB（`HUB_DB_PATH` 指到 `qa/tmp/`，勿污染开发库）跑 pytest、OpenAPI 校验、冷启动流程、并发/幂等/恢复脚本；写 `qa/api/*.md` 与 `qa/scripts/*`。
- 前端就位后：`npm run build`/`npm run test`，Playwright（装在 `qa/` 自己的 package.json，勿改 frontend 依赖）跑四尺寸、六页导航、状态映射、任务轮询与 202→终态、无控制台错误、无溢出；截图放 `qa/screenshots/`。
- 每个 FAIL 给：复现命令、请求/响应脱敏片段、期望 vs 实际、证据文件路径。禁止把"未测"写成 PASS；禁止修改代码让测试通过。
- 安全项（T14/T15/T16）用注入串（`<script>`、超长 token、伪造 Origin、错 CSRF）实测，检查响应/日志/通知无明文。
- 回归：返工后只跑受影响项 + 全量冒烟，更新矩阵状态与 `qa/REPORT.md`（含"未测项清单"）。

## 回报
- 第一步完成立即回总控：矩阵文件绝对路径、条目数、覆盖缺口、你建议的优先级。
- 每轮验收结束回总控：通过/失败/未测计数、FAIL 列表与复现命令、证据路径。
- 只向额度总控回报，不向其他 bot 派单，不改产物。
