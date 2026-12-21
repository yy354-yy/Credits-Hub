# 返工：TRAE 网页 GetUserToken 主机名写错（项 56）

2026-12-21 业主实测发现：用 `POST https://www.trae.cn/cloudide/api/v3/common/GetUserToken` 拿 token 时，
www.trae.cn 返回的是 HTML（`<!doctype html>`，边缘 WAF/站点首页），不是 JSON —— 网页端自己的 JS 调的是
`getWebsiteApiUrl()`，CN 的网页 API 主机是 **`https://api.trae.cn`**（已实测：`POST https://api.trae.cn/cloudide/api/v3/common/GetUserToken` 无 cookie 返回 401 JSON；带 `Origin: https://www.trae.cn` 时有 `Access-Control-Allow-Origin: https://www.trae.cn` + `Access-Control-Allow-Credentials: true`）。

## 要改（backend/app/adapters/trae_real.py）

- `_fetch_web_token` 的 URL 从 `WEB_BASE` 改为 **`https://api.trae.cn`** + `USER_TOKEN_PATH`；`Origin`/`Referer` 保留 `https://www.trae.cn` / `https://www.trae.cn/agent`（CORS 白名单就是它）。
- 若 200 但响应不是 JSON（HTML 挑战页等），给中文人话错误（现有「TRAE 网页令牌接口返回异常，请重新复制 Cookie」可保留/更明确）。
- 单测同步（现有 mock transport 断言 www.trae.cn 的用例改到 api.trae.cn），全量 `cd backend && python -m pytest -q` 必须全绿。
- `dispatch/trae-web-session-howto.md` 和错误文案里提到 `www.trae.cn/cloudide/...` 的地方改为 `api.trae.cn`；说明复制 Cookie 时要从 Network 里 **域名是 `api.trae.cn` 的请求**（如 CheckLogin / web_user_ent_usage 等）复制 Request Headers 的 `Cookie:` 整行。

## 不用改

- 裸 `Cloud-IDE-JWT` / `GetUserToken` 响应 JSON 直接粘贴的导入路径不变（这条已能被业主在 Console 里直接用来试）。
