# 派单：TRAE CN 支持网页 session 导入登录（项 56）

2026-12-21 业主原话：「你给trae cn添加一个 网页的数据进行登录，我试试，但是写明白怎么取到这个session，这样如果网页端我能直接取 登录也方便一点」

## 已查清的事实（省得重查）

- TRAE 网页端 `https://www.trae.cn/agent`（React SPA，JS 在 `lf-cdn.marscode.cn/.../trae-web-mono/static/js/main.6e065e72.js`）的登录态是一条 **www.trae.cn 的 Cookie**（`fetch(..., {credentials:"include"})`）。
- 网页端拿 token 的方式：`POST https://www.trae.cn/cloudide/api/v3/common/GetUserToken`（带 Cookie）→ `{"Result":{"Token":"<jwt>","ExpiredAt":...}}`。
- 拿到后请求头用的是 `Authorization: Cloud-IDE-JWT <Token>` 或 `x-cloudide-token: <Token>`，和 `backend/app/adapters/trae_real.py` 现在的 `_headers()` 一致（`Authorization: Cloud-IDE-JWT` + `X-Cloudide-Token`）。
- 网页端 JS 里**没有** `iCubeAuthInfo://icube.cloudide`，那是桌面端 `storage.json` 的键。

## 后端（额度后端，写 backend/ + tests/）

1. `trae_real.parse_import(raw)` 增加网页来源的输入格式（保持对 storage.json / 解密 JSON 的兼容）：
   - **Cookie 串**：`a=1; b=2; ...`（或 `Cookie: ...`）→ 解析出 cookie，`POST https://www.trae.cn/cloudide/api/v3/common/GetUserToken`（带 Cookie 头，`Content-Type: application/json`，空 body 或 `{}`，`credentials` 语义即 Cookie），取 `Result.Token` 作为 access_token、`Result.ExpiredAt` 作为 expires_at；同时保留 cookie 串（加密存储）供后续换取新 token / 刷新。
   - **裸 token**：`eyJ...` 开头的 JWT，或 `Cloud-IDE-JWT <jwt>`、`Bearer <jwt>`、`x-cloudide-token: <jwt>` 的整行/整段 → 直接用。uid 从 JWT 里取（`_jwt_uid`），取不到报中文错误。
   - 建议再兼容 `GetUserToken` 的 JSON 响应（`{"Result":{"Token":...}}`）直接粘贴。
2. `_headers()` / `_request()` 与余额、状态、签到、校验路径确认用上面拿到的 token 能通；若 `GetUserToken` 返回 401/403/cookie 过期，错误信息用中文人话提示「网页登录态已失效，请重新复制 Cookie」。
3. 错误信息中文、不泄露 token/原始响应（按 BANLIST）。
4. 单测：cookie 串解析、裸 JWT、Cloud-IDE-JWT 前缀、GetUserToken JSON、错误路径（非 JSON、空、无效），用 mock transport，不真联网。
5. 真实测试：业主会提供一个真实网页 session（或先用现有账号/真实 cookie 试）→ 抓到真实 200 后回报：登录绑定成功、状态/余额/签到各一次结果（只报状态码与数值，不打 token）。
6. 把「怎么取网页 session」的准确步骤写进 `dispatch/` 回报或 `EVIDENCE`，供前端文案引用。

## 前端（额度前端，写 frontend/）

`frontend/src/utils/importCopy.ts` 的 `trae_cn` 文案改成说明网页取法（保留桌面 storage.json 兼容），大意：

- 「TRAE 网页登录态（Cookie 或 Cloud-IDE-JWT）」
- 步骤：打开 https://www.trae.cn/agent 并登录 → F12 开发者工具 → Network → 选任意一个 `trae.cn` 的请求 → Request Headers 里复制 `Cookie:` 整行粘贴（推荐）；或找 `Authorization: Cloud-IDE-JWT ...` / `x-cloudide-token` 的值复制粘贴。
- 仍支持桌面端 `storage.json` 整段粘贴。
- 更新对应单测与 build（`npm run test` / `npm run build`）。

## 交付与验收

- 后端回：改了哪些文件、pytest 结果、真实测试结果（无真实 cookie 就说明等业主提供）。
- 前端回：改动文件、vitest/build 结果。
- 完成后我（额度总控）集成并部署到服务器让业主试。
