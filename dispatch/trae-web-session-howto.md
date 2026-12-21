# TRAE CN 网页登录态怎么取（项 56）

适用页面：https://www.trae.cn/agent （国际版 trae.ai 不支持每日签到，也不是本导入方式的目标）。

## 方式一：复制 Cookie（推荐，可自动续期）

1. 用浏览器打开 https://www.trae.cn/agent 并完成登录，确认已进入工作台（能看到账号头像/额度）。
2. 按 `F12` 打开开发者工具，切到 **Network（网络）** 面板，勾选 **Preserve log（保留日志）**。
3. 刷新页面，或在页面里点任意一个操作；在请求列表里点任意一个**域名是 `api.trae.cn` 的请求**
   （例如 `CheckLogin`、`web_user_ent_usage` 或 `GetUserToken`；不要从 `www.trae.cn` 的页面请求里取）。
4. 在 **Request Headers（请求标头）** 里找到 `Cookie:` 这一行，复制冒号后面的完整内容
   （形如 `a=1; b=2; c=3; ...`），粘贴到导入框。把 `Cookie:` 前缀一起复制也可以。
5. 导入时后端会用这个 Cookie 调 `POST https://api.trae.cn/cloudide/api/v3/common/GetUserToken`
   换取 JWT；Cookie 会加密保存，令牌过期时用同一 Cookie 自动重新换取。
   （注意：`www.trae.cn/cloudide/api/v3/common/GetUserToken` 返回的是 HTML 页面，不是 JSON，请勿用它。）

## 方式二：直接复制 JWT（有效期较短，过期需重取）

1. 同一 Network 面板里找到域名是 `api.trae.cn` 的 `GetUserToken` 请求（登录或刷新页面后出现），
   点开 **Response（响应）**，能看到 `{"Result":{"Token":"eyJ...","ExpiredAt":...}}`。
   也可以复制整个响应 JSON 直接粘贴。
2. 复制 `Result.Token` 的完整值（`eyJ...` 开头）粘贴；或复制请求头里的整行：
   - `Authorization: Cloud-IDE-JWT <Token>`
   - 或 `x-cloudide-token: <Token>`

如果 Network 里没看到 `GetUserToken`：在已登录的 www.trae.cn 页面打开 Console（控制台），执行：

```js
fetch("https://api.trae.cn/cloudide/api/v3/common/GetUserToken", {
  method: "POST",
  credentials: "include",
  headers: { "Content-Type": "application/json" },
  body: "{}",
}).then(r => r.json()).then(console.log)
```

打印出的 `Result.Token` 即方式二要复制的 JWT。

## 方式三：桌面端 storage.json（兼容保留）

仍支持原有桌面端登录态：粘贴 TRAE 桌面端 `storage.json` 里的登录态内容，或已解密的 JSON 记录
（含 `iCubeAuthInfo://icube.cloudide` 或 `token` + `user_id`）。

## 常见提示

- 「网页登录态已失效，请重新复制 Cookie」：网页 Cookie 过期/被登出，重新登录 www.trae.cn 后，
  从域名是 `api.trae.cn` 的请求里按方式一重取 Cookie。
- 「TRAE 网页令牌接口返回异常（不是 JSON，可能是网页验证页），请从 api.trae.cn 的请求重新复制 Cookie」：
  多半是复制了 `www.trae.cn` 请求的 Cookie 或撞到验证页，按方式一从 `api.trae.cn` 的请求重取。
- 「无法从 TRAE 令牌中解析用户 ID，请确认粘贴的是完整 JWT」：JWT 没复制全，或粘成了别的字符串。
- 「无法识别 TRAE 登录态，请粘贴网页 Cookie / Cloud-IDE-JWT 或导出 storage.json」：内容格式不对。
- 「TRAE 设备校验未通过，请在客户端重新登录后导入」：上游签到返回 code 9074，网页来源也可能触发，
  需按客户端要求处理设备校验。
