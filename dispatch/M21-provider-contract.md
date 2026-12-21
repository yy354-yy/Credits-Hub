# M21 接口约定（新增供应商：TRAE CN / Qoder CN / MiniMax Code）

冻结时间：2026-12-17。这是 CONTRACT v3.0 的增量附录，冲突时以本文件为准，其他一切不变。
后端与前端都按本文件实现；实现中发现的偏差必须先回报总控，由总控改本文件，不得各自悄悄改形状。

## 0. 总则

- 只做真实接口。没有凭据/没有实现的能力一律「未接入」，返回 `422 UNSUPPORTED_OPERATION`，不得编造数据。
- 凭据一律走既有 `CLI_AUTH` 加密存储（Fernet，按 account_id 派生），日志与响应绝不出现 token 明文。
- 失败分类沿用 CONTRACT §12：`401/403` → `AUTH_REQUIRED`；`session expired / 12153 / Offline user session not found` → `EXPIRED`；网络/5xx/429 → 退避并保持 `VALID`。
- 三个平台 `region` 固定 `CN`。

## 1. 平台元数据

`GET /api/v1/platforms` 每项新增两个字段（其余不变）：

```json
{
  "platform_id": "trae_cn",
  "live_enabled": true,
  "manual_only": false,
  "capabilities": ["BALANCE_READ", "CHECKIN_STATUS", "CHECKIN_CLAIM", "VALIDATE"],
  "login_methods": ["DEVICE_CODE"]
}
```

- `login_methods` 取值：`QR`（WorkBuddy）、`IMPORT`（TRAE / Qoder / MiniMax）。`DEVICE_CODE`、`PAT` 为保留值，只有后端证明服务端可完成时才允许声明。
- 未接入平台：`live_enabled=false`、`capabilities=[]`、`login_methods=[]`。
- 人工记账平台（`qwen_office` / `codearts_doer` / `doubao_work`）：`live_enabled=false`、`login_methods=[]`、`manual_only=true`，`capabilities=["MANUAL_ONLY"]`。这与「未接入」是两类：前者产品上明确「只人工提醒」，后者是尚未接入真实接口；前端两者都禁用「添加账号」。
- 已接入平台：`live_enabled=true`（由 manifest 能力驱动，**不得在启动时按写死的 id 列表复位**，否则重启会把新供应商降级为未接入），`capabilities` 至少含 `VALIDATE`。
- 前端不得硬编码平台能力，一律读这里的字段决定按钮与文案。

## 2. 登录会话（统一入口，扩展既有接口）

`POST /api/v1/auth/sessions`

```json
{ "platform_id": "trae_cn", "method": "DEVICE_CODE", "payload": {} }
```

`method` 缺省时按平台的 `login_methods[0]`。

### 2.1 TRAE CN（IMPORT：导入桌面端登录态）

> 2026-12-17 修订：TRAE 续期必须带桌面端安装私钥签名的 `DeviceProof`，服务器侧无法独立完成登录，故改为导入，不做假设备码。

```json
{ "platform_id": "trae_cn", "method": "IMPORT", "payload": { "auth_json": "<Trae 登录态 JSON>" } }
```

- 必须字段：`token`（或 `access_token`）、`refresh_token`、设备私钥（用于 DeviceProof）。缺私钥时 `FAILED`，`safe_reason`「缺少设备密钥，无法自动续期，请在 Trae 桌面端重新导出」。
- 解析后加密存库，立即做一次 `VALIDATE`（查询一次签到状态）。
- 凭据结构与请求头按参考实现：`Authorization: Cloud-IDE-JWT <token>`、`X-Cloudide-Token`、`x-device-id`、`x-ide-version-code`、`x-device-type`。
- 签到（无需逆向签名，可做）：`GET {host}/trae/api/v2/ug/checkin_credits/status`、`POST {host}/trae/api/v2/ug/checkin_credits/claim`，`host` 取自凭据，默认 `https://api.trae.cn`。
- 续期：`POST /cloudide/api/v3/trae/oauth/ExchangeToken`，body 含 `RefreshToken` 与 `DeviceProof{Signature,Timestamp,Nonce}`（设备私钥 RSA 签名）；无私钥时 `AUTH_REQUIRED`，`safe_reason`「缺少设备密钥，无法自动续期，请在 Trae 桌面端重新导出登录态」。
- 若后端能证明服务端设备码可行，再单独加 `DEVICE_CODE`，不得先声明后补实现。

### 2.2 Qoder CN（IMPORT：客户端登录令牌）

```json
{ "platform_id": "qoder_cn", "method": "IMPORT", "payload": { "auth_json": "{\"security_oauth_token\":\"...\"}" } }
```

- 也接受直接粘贴令牌字符串（前端统一放在 `auth_json`，服务端两种都认）。
- 服务端调 `GET https://openapi.qoder.com.cn/sash/api/v1/me/campaigns` 校验（`Authorization: Bearer`、`Cosy-ClientType: 10`、`User-Agent: Qoder`）。
- 成功：`201 {id, state:"AUTHORIZED", account:{...}}`；失败：`201 {id, state:"FAILED", safe_reason:"令牌无效或已过期，请在 Qoder 客户端重新登录后导出"}`。
- 余额/额度：可读 `GET /sash/api/v2/me/usage` 的 `qoderUsage`（`addOnQuota`）；无数据显示时 `balance=null`，不得填 0 冒充。
- 领取：`POST /sash/api/v1/me/campaigns/{campaignId}/claim`，body 空串；`replayed=true` 视为已领；领取后 1.2s 复查列表确认 `CLAIMED`；区分 `not-refreshed`（UTC+8 10:00 前）/ `ineligible`（体验版）/ `not-activated`。

### 2.3 MiniMax Code（IMPORT，导入登录态）

```json
{ "platform_id": "minimax_cn", "method": "IMPORT", "payload": { "auth_json": "<粘贴或上传的登录态 JSON>" } }
```

- 服务端解析并校验必填字段（`accessToken` 或 `refreshToken`），成功后写入加密凭据并立即做一次 `VALIDATE`。
- 结构不合法：`201 {state:"FAILED", safe_reason:"这不是有效的 MiniMax 登录态文件，请重新导出"}`。
- 前端提供「粘贴 JSON / 上传文件」两种输入，**不在前端解析**。
- **红线（2026-12-17 定）**：该平台接口需要客户端逆向出来的 `x-signature`；Hub **不移植逆向签名**，不实现 claim。只读接口能不带签名调通就接，调不通时返回 `NEEDS_HUMAN`，`safe_reason`「该平台接口需要客户端签名，Hub 不做逆向签名，请在客户端内签到」。
- 已知副作用：刷新会轮换 `refreshToken`，服务端刷新后桌面端会被顶掉（服务端不回写客户端 `auth.json`）。文档必须写明，不假装无影响。

### 2.4 既有 WorkBuddy 流程不变

`method=QR`，仍返回 `auth_url`，前端本地画二维码；字段兼容原实现。

## 3. 查询会话

`GET /api/v1/auth/sessions/{id}` 在 PENDING 时额外返回 `user_code`、`verify_url`（若平台有）；`state` 枚举不变（`PENDING|AUTHORIZED|EXPIRED|FAILED|CANCELED`）。

`DELETE /api/v1/auth/sessions/{id}` 不变（取消后不建账号）。

补充规则（2026-12-17 裁定）：

- `POST /api/v1/auth/sessions` 接受可选 `account_id`：带上时新凭据写入该已有账号，不新建；不带才新建。同平台同 uid 去重。
- 同步校验方式（`IMPORT`/`PAT`）在校验中不接受取消；只有异步方式（`DEVICE_CODE`/`QR`）可 `DELETE` 取消。
- `auth_url` / `verify_url` 只允许 `https://`；平台返回 `http://` 时后端不返回该字段，`safe_reason` 说明原因，前端永不渲染 http 链接。
- `expires_at`：`PENDING` 必返，其余状态不要求。

## 4. 签到与余额

接口形状完全不变：`POST /api/v1/jobs/checkin`、`POST /api/v1/jobs/balance`、`GET /api/v1/jobs/{id}`。

- 每个平台按自身能力返回 `result`：有 `BALANCE_READ` 的平台必须返回 `balance` 快照；只有签到没有余额的平台（如 TRAE 若确认无余额接口）在 `capabilities` 里去掉 `BALANCE_READ`，前端据此隐藏余额列。
- 签到成功/已签到/无资格分别映射到既有 `result.code`（`SUCCESS` / `ALREADY_DONE` / `NOT_ELIGIBLE`），不新增状态机状态。

## 5. 前端规则

- 新增平台登录入口按 `login_methods` 渲染：DEVICE_CODE → 验证码+链接；PAT → 密码框；IMPORT → 文本域+文件选择。
- 未接入平台（`capabilities=[]`）显示「尚未接入」，按钮禁用，不显示假数据。
- 所有时间按账号时区（默认 `Asia/Shanghai`）展示；数字用千分位。
- 空态、加载态、错误态都必须有，不允许白屏或 `undefined`。
