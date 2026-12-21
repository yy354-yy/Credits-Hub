# M20 三平台接入规格（只读调研，未改业务代码）

状态：待总控确认；本文只给规格、优先级和风险。未修改 `app/`，未发任何真实平台请求，未写运行库。

参考源码（浅克隆到 `%TEMP%\hub_m20_refs`，只读）：

| 仓库 | 本次提交 | 用途 |
| --- | --- | --- |
| https://github.com/canyexuanfan/agent-checkin-automation | `1969150430df2307cc66ba5b5323e2bfccd8ab41` | MiniMax Code 本机令牌、刷新、签到 |
| https://github.com/Origin-XiChen/AutoCredit | `fbba08cb309acdbc824aa4b83c512b68500538a5` | TRAE / Qoder / MiniMax 适配器 |
| https://github.com/hulibuld/dsh-get-it-for-free | `9dd9226ae48f2a9db845bd06e869b8ba83757b4a` | TRAE 桌面端存储解密、DeviceProof、Qoder 领取轮询 |

行号均指上述提交的源码，不是猜测字段。

## 1. 实施顺序建议

| 顺序 | 平台 | 理由 |
| --- | --- | --- |
| P0 | Qoder | PAT 换 jobToken 的契约最清晰，接口少，全部是 JSON；无需本机客户端文件或设备签名，最适合先打通 |
| P1 | MiniMax Code | 有本机 auth.json 和 OAuth 刷新两条来源；签到接口简单，但存在刷新令牌轮换和请求头差异 |
| P2 | TRAE CN | 需要解密桌面端 storage、设备指纹和 DeviceProof；上游对设备/客户端标识敏感，最容易触发风控 |

如果总控要求按平台清单顺序，则把 TRAE 放第一批也可以，但应接受它是三者中返工概率最高的。

## 2. 公共适配器契约

建议在现有 `executor` 的真实执行分支增加平台分发，不改 `claim_one`、租约、同账号互斥、fence 和 M19 唤醒：

```text
PlatformAdapter
  detect(account) -> {ready, reason}
  probe(account) -> {auth_status, balance?, evidence}
  checkin(account) -> {state, reward?, evidence}
  refresh(account) -> {auth_status, credential_patch?}
```

统一状态映射：

| 上游情况 | 本地状态 |
| --- | --- |
| 无凭据 / 本机登录态缺失 | `AUTH_REQUIRED`，中文原因 |
| 401/403、PAT 失效、refresh 失败 | `AUTH_REQUIRED`，不自动重试超过一次 |
| today already claimed | `SUCCESS`（幂等）或 `ALREADY` 语义，不能当失败重试 |
| 上游明确“未开放/无资格” | `NEEDS_HUMAN`，保留原始 code |
| 网络/5xx/不可解析 | `RECONCILE` 或可重试失败，按现有 job 语义 |
| 上游返回无法解释的新字段 | `NEEDS_HUMAN`，不合成余额或奖励 |

凭据格式建议（继续走现有 Fernet + account/platform/format 绑定）。平台记录已存在：
`minimax_cn`（单位 `minimax_points`）、`qoder_cn`（`qoder_credits`）、`trae_cn`（`trae_credits`），
见 `backend/app/adapters/manifest.py:14-59`；当前三者 capabilities 为空、`disabled_reason` 为“该平台尚未接入真实接口”，
实现时只替换真实能力，不新增重复平台。

| 平台 | format | 字段 |
| --- | --- | --- |
| Qoder | `QODER_PAT` | `personal_token`、`region`、`machine_id` |
| MiniMax Code | `MINIMAX_MCODE` | `access_token`、`refresh_token`、`expires_at_ms`、`region`、`generation` |
| TRAE CN | `TRAE_STORAGE` | `access_token`、`refresh_token`、`user_id`、`device_id`、`machine_id`、`host`、`ide_version` |

禁止把任何 token、PAT、refresh token、设备私钥写入日志、job evidence、审计详情或测试快照。

## 3. Qoder

### 3.1 凭据与区域

- 来源是用户提供的个人访问令牌 PAT，不是浏览器 Cookie。
- 国内 API：`https://openapi.qoder.com.cn`；国际：`https://openapi.qoder.sh`。
  见 `AutoCredit/src/main/checkin/qoder.ts:17-18`。
- PAT 存在本地加密凭据里；界面只显示掩码。

### 3.2 交换 jobToken

```http
POST {openApi}/api/v1/jobToken/exchange
Content-Type: application/json
Accept: application/json
User-Agent: AutoCredit/1.0
Cosy-Version: 1.0.1
Cosy-ClientType: 5

{"personal_token":"<PAT>"}
```

- 成功取 `token`；401/403 视为 PAT 无效。
  见 `qoder.ts:142-169`。
- Qoder 的 jobToken 是短期令牌；没有公开的 refresh token 端点，PAT 失效只能让用户重新生成。

### 3.3 读取账号与活动

```http
GET {openApi}/api/v1/userinfo
Authorization: Bearer <jobToken>
```

```http
GET {openApi}/sash/api/v1/me/campaigns?forceRefresh=true
Authorization: Bearer <jobToken>
Cosy-ClientType: 10
Cosy-Version: 1.13.3
Cosy-MachineId: <machineId>
Cosy-MachineOS: x86_64_windows | aarch64_windows
Cosy-MachineHostname: <hostname>
```

可选设备绑定头：`Cosy-MachineToken`、`Cosy-MachineCode`、`Cosy-MachineType`。
见 `qoder.ts:171-230`。

### 3.4 领取

```http
POST {openApi}/sash/api/v1/me/campaigns/{campaignId}/claim
Authorization: Bearer <jobToken>
Content-Type: application/json

{}
```

- `actionType=CLAIM_BENEFIT`，优先 `benefit.kind=CREDITS` 或 `amount=100` 的活动。
  见 `qoder.ts:232-239`。
- 领取后 `status` 为空或 `CLAIMED` 视为成功；`replayed=true` 时重新拉活动列表确认。
  见 `dsh-get-it-for-free/src/qoder-checkin.js:149-180`。
- `BLOCKED` 可能是上游先受理、稍后到账；应先重查一次活动列表，只有仍未 `CLAIMED` 才报待人工。
  见该仓库 `README.md:54`。
- 2026-11-19 起免费体验版不再开放每日 100 Credits；试用/付费订阅才可领。这类“无资格”不应反复重试。
  见 `qoder-checkin.js:119-123`。

### 3.5 余额语义

Qoder 没有通用“账户余额”接口。可展示的是活动金额/已领金额，不应把它伪装成可用 Credits 总额。若产品坚持显示余额，需要另找官方 usage 端点并取得证据。

## 4. MiniMax Code

### 4.1 本机登录态

候选路径：

```text
%USERPROFILE%\.minimax\auth\prod\cn\mcode-public\auth.json
%USERPROFILE%\.minimax\auth\prod\io\mcode-public\auth.json
```

也支持 `MINIMAX_DATA_DIR`、`MAVIS_DATA_DIR` 自定义目录。
见 `AutoCredit/src-tauri/src/checkin/minimax.rs:91-145`。

`auth.json` 的 `records` 中以 `com.minimax.mcode.oauth.` 开头的记录，取 `expiresAtMs` 最大的一条，读取 `accessToken`、`refreshToken`、`expiresAtMs`、`generation`。
见 `minimax.rs:148-178`；`agent-checkin-automation/minimax-checkin/minimax_checkin.py:74-101`。

### 4.2 刷新

```http
POST https://account.minimax.cn/oauth2/token
Content-Type: application/x-www-form-urlencoded
User-Agent: MiniMaxCode/3.0.72

grant_type=refresh_token&client_id=mcode-public&refresh_token=<refreshToken>
```

- 响应 `access_token`、可选轮换后的 `refresh_token`、`expires_in`。
  见 `minimax_checkin.py:131-194`。
- 参考脚本会回写客户端 `auth.json` 并把 `generation` 加一，避免客户端认为令牌过期；这一步会改客户端文件，M20 不应默认做。
- 若不回写，轮换后的 refresh token 只存在我们这边，客户端旧 refresh token 可能作废。需要总控明确是否允许写客户端文件；建议 MVP 只读、不自动刷新，401 直接 `AUTH_REQUIRED`。

### 4.3 签到接口

主机：`https://agent.minimaxi.com`

```http
GET /minimax-cloud/api/v1/signin/status?timezone_id=Asia%2FShanghai
Authorization: Bearer <accessToken>
```

```http
POST /minimax-cloud/api/v1/signin/claim?timezone_id=Asia%2FShanghai
Authorization: Bearer <accessToken>
Content-Type: application/json

{}
```

- 新版 `mmoat_` 令牌用 `Authorization: Bearer`；旧 JWT 用 `token` 头。见 `minimax_checkin.py:414-419`。
- AutoCredit 的实现只发 `Authorization: Bearer`，并带 `timezone_id`。见 `minimax.rs:300-345`。
- `agent-checkin-automation` 还计算 `x-signature`、`yy` 和设备参数。见 `minimax_checkin.py:350-405`。两套实现请求头不一致，是本平台最大的不确定性；未用真实请求确认前不能把签名算法当既定契约。

状态字段（AutoCredit）：

- `data.days[]` 找 `is_today=true`，读 `day_no`、`status`、`points`、`bonus_points`。
- `status=3` 已签到；`status=2` 可签；`status=1` 未开放。见 `minimax.rs:263-280`。
- 领取 `data.claim_result=1` 成功，`2` 已领取，其他值失败；奖励为 `points+bonus_points`。见 `minimax.rs:282-293`、`523-547`。

### 4.4 余额语义

签到状态只提供积分/奖励，不保证提供账户总余额。不要用奖励值反推余额；没有官方余额端点时，余额字段留空并说明。

## 5. TRAE CN

### 5.1 桌面端登录态

- 只读桌面端 `storage.json`，不写回；键 `iCubeAuthInfo://icube.cloudide` 的值是 AES-128-CBC 包装的 base64。
- 解密流程：6 字节头判断 `aes` / `aes-private`，38 字节随机数，sha512 派生 key/iv，明文前 64 字节是 sha512 校验。
  见 `dsh-get-it-for-free/src/trae-desktop.js:3-51`。
- 候选路径包含 `Trae CN`、`TRAE SOLO CN`、`Trae`、`TRAE SOLO` 的 `User/globalStorage/storage.json`。
  见 `trae-desktop.js:62-80`。
- 需要读取：`token`、`refreshToken`、`userId`、`host`、设备 ID、machine ID、`ideVersion`。
  见 `AutoCredit/src/main/checkin/trae.ts:155-177`、`dsh.../trae-desktop.js:157-165`。

### 5.2 请求头

```http
Authorization: Cloud-IDE-JWT <token>
X-Cloudide-Token: <token>
x-uid: <userId>
x-app-id: 6eefa01c-1036-4c7e-9ca5-d891f63bfcd8
x-device-id: <deviceId>
x-machine-id: <machineId>
x-request-id: <uuid>
x-ide-version: <ideVersion>
x-ide-version-code: <version without dots>
x-device-type: windows|mac|linux
x-os-version: Windows <ver>|Darwin <ver>|Linux <ver>
Content-Type: application/json
```

见 `trae.ts:155-177`。

### 5.3 签到

主机默认 `https://api.trae.cn`。

```http
POST /trae/api/v2/ug/checkin_credits/status
body {}
```

```http
POST /trae/api/v2/ug/checkin_credits/claim
body {}
```

- `code != 0` 视为失败并保留 `message`；`checked_in=true` 直接幂等成功。
- 状态里的 `credits + extra_credits` 是展示值；领取成功从 `gained_credits`、`credits_gained`、`reward`、`extra_credits`、`credits` 依次取。
  见 `trae.ts:282-405`。

### 5.4 刷新

普通刷新：

```http
POST {host}/cloudide/api/v3/trae/oauth/ExchangeToken
Content-Type: application/json

{"ClientID":"ono9krqynydwx5","RefreshToken":"<rt>","ClientSecret":"-","UserID":"<uid>"}
```

见 `trae.ts:179-195`。

但桌面端签发的 refresh token 只认桌面端客户端标识，旧接口会返回 `10101`。此时需要桌面端 v3 续期：
用本机设备私钥对
`POST\n/cloudide/api/v3/trae/oauth/ExchangeToken\n<clientId>\n<refreshToken>\n<timestamp>\n<nonce>`
做 sha256 签名，body 带 `DeviceInfo` 和 `DeviceProof`。
见 `dsh.../README.md:64`、`trae-desktop.js:229-298`。

当前没有拿到 TRAE 真实设备私钥/客户端标识的完整矩阵，**DeviceProof 只能先做接口占位和 mock 测试，不能声称已可用**。

### 5.5 风控

- 多账号共用设备号会被上游以 `9074` 拒绝；参考实现按账号派生稳定设备号并重试一次。
  见 `dsh.../README.md:66`。
- 国际版 Trae 与 CN 版契约不同，本阶段只做 CN。
- 设备指纹、`x-request-id`、IDE 版本和系统版本都可能参与校验；不能用固定假值长期跑真实请求。

## 6. 测试计划（全部 mock，不联网）

每个平台至少覆盖：

1. 无凭据 -> `AUTH_REQUIRED`，不创建上游请求。
2. 401/403 -> `AUTH_REQUIRED`；最多刷新重试一次。
3. 今日已签 -> 幂等成功，不再调用 claim。
4. 可签 -> 只调用一次 claim，成功写一条 reward event。
5. 上游业务错误 -> `NEEDS_HUMAN`，evidence 含 HTTP 状态和业务 code，不含令牌。
6. 响应缺字段/字段类型变化 -> `NEEDS_HUMAN`，不崩溃、不合成数据。
7. 同账号并发仍由现有互斥保证只有一个 RUNNING。
8. M19 唤醒路径不变：手动入队立即执行，30s 扫描仍可兜底。

建议使用 `httpx.MockTransport` 按 URL/方法断言请求头，特别是 Qoder 的 `Cosy-*`、TRAE 的 `Cloud-IDE-JWT`、MiniMax 的 Bearer/token 分支。

## 7. 需要总控确认的问题

1. **Qoder 区域**：默认只做 `openapi.qoder.com.cn`，还是允许账号配置国际区？
2. **MiniMax 刷新**：是否允许写客户端 `auth.json`（含 `generation+1`）？不允许的话，MVP 遇到 401 只能要求重新登录。
3. **MiniMax 请求契约**：以 AutoCredit 的 Bearer + `timezone_id` 为准，还是以带 `x-signature`/`yy` 的脚本为准？需要一次只读真实探测来定。
4. **TRAE DeviceProof**：是否接受“先 mock、真实续期暂不可用”的交付？若要真实续期，需要设备私钥读取与客户端标识矩阵。
5. **余额展示**：Qoder/MiniMax 没有稳定总余额接口时，是否允许余额留空，而不是显示奖励/估算值？
6. **能力开关**：现有 manifest 已有 `minimax_cn`、`trae_cn`、`qoder_cn` 三个平台（capabilities 为空）。实现时按实际能力补 `BALANCE_READ` / `CHECKIN_STATUS` / `CHECKIN_CLAIM` / `VALIDATE`，没有余额接口的平台不能挂 `BALANCE_READ`。

确认以上 6 点后再写 adapter skeleton 和 mock 测试；在确认前不动 `app/`。
