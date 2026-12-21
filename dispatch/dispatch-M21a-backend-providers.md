# M21 后端：接入 TRAE CN / Qoder CN / MiniMax Code 真实登录与签到

项目根：`C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub`
写边界：`backend/**`、`tests/**`、`backend/REPORT.md`、`backend/openapi.json`。不改前端/qa/docs/根文档；不写 `data/hub.db`；不重启 8080。
**先读 `dispatch/M21-provider-contract.md`，按里面的接口形状实现，不要自己改形状。**

## 参考实现（先克隆到 %TEMP% 再读，不要放进项目）

- `https://github.com/canyexuanfan/agent-checkin-automation`（MIT）：`minimax-checkin/` 是 MiniMax Code 签到最完整实现；WorkBuddy 那部分可对照我们的实现。
- `https://github.com/Origin-XiChen/AutoCredit`：Trae CN 登录态、Qoder/Qoder CN PAT、MiniMax Code OAuth 登录态与刷新。
- `https://github.com/hulibuld/dsh-get-it-for-free`：TRAE 设备码/调试端口、Qoder PAT、CodeArts；接口细节最多，注意它混了模型转发，只取签到/登录相关。

先读代码、把每个平台的端点/header/body/失效码写进 REPORT，再动手。**没有读到的接口不许猜。**

## 交付顺序（每完成一个平台就回报一次，不要等三个全做完）

### 1) Qoder CN（先做，最简单，能最快打通一条新链路）
- `POST /api/v1/auth/sessions` `method=PAT`：服务端校验 PAT → 取账号信息 → 落加密凭据 → `AUTHORIZED`；无效返回 `FAILED` + 人话原因。
- `CHECKIN_STATUS`、`CHECKIN_CLAIM`、`BALANCE_READ`（若 Qoder 有积分/额度查询；没有就从 capabilities 去掉，不要编）。
- token 失效映射 `AUTH_REQUIRED`；每日 10:00 刷新的活动注意时区。

### 2) TRAE CN（设备码 + DeviceProof 是难点）
- `method=DEVICE_CODE`：官方设备码接口 → 返回 `user_code`/`verify_url`；`session_scan` 2s 轮询完成授权。
- 签到状态/签到领取；刷新 token 若需要 DeviceProof（设备密钥），按参考实现生成并说明该密钥如何持久化（加密存库，不放日志）。
- 参考实现提到的「旧接口 + 新 v3 接口 + SOLO 客户端标识」差异要写清楚你选了哪条路、为什么。

### 3) MiniMax Code（IMPORT）
- `method=IMPORT`：解析登录态 JSON（字段按逆向结果），校验后加密存库，立即 VALIDATE。
- 签到 + 积分/余额查询；token 刷新（参考实现里的 refresh 逻辑）。

## 必须遵守

- 平台元数据：`GET /api/v1/platforms` 加 `login_methods`，并按真实能力填 `capabilities`；未接入平台仍是空能力。
- 迁移：需要新表/新列就加 `migrations/00X_*.sql`，schema 版本 +1，启动自动迁移；不要破坏既有数据。
- 测试：`httpx.MockTransport` 桩真实响应形状，**测试里禁止真实网络**；`pytest -q` 全绿（当前 163）。
- 安全：token 只进加密库；日志/响应/审计只出现 masked 值。
- 发现 M21 契约里写错或写不清的地方，**先回报总控**，不要单方面改接口。

## 回报内容

每个平台：改了哪些文件、端点清单、pytest 数字、哪些是「按参考实现写好但无真实凭据未实测」、移植了哪些上游文件的哪些函数（我要更新 NOTICE 的 MIT 归属）。
