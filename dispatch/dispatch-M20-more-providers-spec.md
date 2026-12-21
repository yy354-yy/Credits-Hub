# M20 后端：接入更多真实供应商（TRAE CN / Qoder / MiniMax Code）

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`、`backend/openapi.json`。不改前端/qa/docs/根文档/CONTRACT；不写 `data/hub.db`、不重启 8080。

业主指令（2026-12-17）：把其他支持同类做法的供应商也接上。总控已调研，结论：**同一套官方授权链路只有 WorkBuddy**；其余平台是不同登录方式，但都有可参考的开源实现。

## 参考实现（先由后端克隆/读取，不要凭想象）

- `https://github.com/canyexuanfan/agent-checkin-automation`（MIT）：WorkBuddy 扫码 + vault、`minimax-checkin/`（MiniMax Code 每日签到，token 来源 `%APPDATA%\MiniMax`）。
- `https://github.com/Origin-XiChen/AutoCredit`：Trae CN（登录态）、Qoder/Qoder CN（PAT 写入）、MiniMax Code（`~/.minimax/auth` OAuth 登录态 + 到期刷新）。
- `https://github.com/hulibuld/dsh-get-it-for-free`：TRAE（设备码/授权回调/调试端口）、Qoder（PAT）、CodeArts（AK-SK）、MiniMax 等，接口细节最全。

放到 `dispatch/reference/<repo>/`（总控目录，读即可；需要落盘时先问总控，或克隆到临时目录并注明来源）。

## 第一阶段（本周）：只做规格 + 适配器骨架 + mock 测试，不做真实写操作

对每个平台产出一份 `backend/docs/integration-<platform>.md`（或 REPORT 章节）：
1. 登录/凭据获取方式：QR？设备码？PAT 粘贴？本地登录态文件？
2. 端点 + 方法 + header + body（签到、签到状态、积分/余额查询、token 刷新）。
3. 失败分类与失效标记（token 过期、会话失效、风控码）。
4. 是否需要客户端指纹/设备密钥（TRAE 提到 DeviceProof，重要，写清楚）。
5. 与 CONTRACT §12 的差异，以及前端要新增的输入框（如 PAT）。

平台优先级：
1) **TRAE CN**（登录态/设备码，签到有实际收益）
2) **Qoder / Qoder CN**（PAT，最简单，先做通一个证明链路）
3) **MiniMax Code**（OAuth 登录态，含自动刷新）

## 第二阶段（规格评审通过后）

实现真实适配器：`checkin` / `checkin_status` / `balance`（或积分）、凭据加密存储、`auth_status` 分类、失败退避；前端新增对应平台登录入口与能力。

## 硬约束

- 不使用任何模拟数据；未拿到真实凭据的平台适配器注册为「未接入」，不得返回伪造结果。
- 不内置任何厂商凭据；不在日志/响应暴露 token。
- 只读取与签到/积分相关的官方接口，不做模型转发（转 API 属于另一产品，不做）。
- 测试用 `httpx.MockTransport` 桩真实响应形状；`pytest` 全绿（当前 171）。

## 回报

先只回报「规格文档 + 优先级 + 风险（尤其 TRAE DeviceProof 与 Qoder PAT 风控）」，等总控与业主确认后再写适配器。不要现在动运行库或重启服务。
