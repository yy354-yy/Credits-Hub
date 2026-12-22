# 芝麻通道登录态自动续期 / 到期提示修复证据

- 工作区：`D:\HUB\AI-Credits-Hub-latest-2026-12-21\AI-Credits-Hub`
- 基线：`f2a754d`（动手前工作树干净）
- 本轮范围：仅本地代码、测试与报告；**未部署、未重启线上服务、未 push、未建 PR、未写线上数据库、未触发真实上游 refresh 压测**。
- 线上检查方式：上一轮使用只读 SSH 做了有限查询（host key 通过 `ssh-keyscan` 自采指纹做 TOFU 固定，**这不是独立可信身份验证**）。因当前没有可信渠道核验过的主机指纹，本轮已按协调者要求暂停进一步 SSH，不扩大扫描，也不把旧网关代码细节表述为“已独立核对”。旧网关观察值仅作为待可信主机核验的参考记录；凭据、完整手机号、JWT、请求头与 systemd 环境变量均未落盘或输出。

## 1. 结论先说

**线上自动续期实际是成功的，问题主要是展示口径与刷新窗口不匹配，而不是“续期坏了”。** 4 个启用中的芝麻账号均为 `auth_status=VALID`，线上日志持续出现 `POST /agent/system/login/token/refresh` HTTP 200 与 `hub.keepalive refreshed zhima token ...`，审计为 `scheduler` 发起的 `auth.refresh`，没有 `auth_expired` 出站通知，探针也已清空。

但 Hub 的 `expires_at` 始终约等于“最近一次刷新时间 + 24 小时”，而前端在剩余 72 小时内就显示“登录态将在约 N 小时后过期”。由于每 30 分钟调度扫描都会刷新并把有效期再推到 24 小时后，页面就永远停在“约 24 小时后过期”的告警状态。此次修复让后端明确返回“该健康凭据可自动续期”，前端据此显示“登录态自动续期（当前有效期至 …）”；真正过期或续期失败时仍保留告警和重新登录提示，其他渠道不变。

## 2. 线上只读证据（已脱敏）

### 2.1 服务与进程

- 上一轮有限查询未找到 `zhima.service`，只观察到候选单元 `/etc/systemd/system/zhima-gateway.service`；由于当时主机指纹为自采 TOFU，本轮没有可信指纹，不再继续 SSH 复核该候选单元，也不对全盘做扫描。
- 上一轮观察记录显示 `zhima-gateway.service` 自 `2026-12-21 15:01:06 CST` 起为 `inactive (dead)`，Hub 容器 `ai-credits-hub` 为 active、启动于 `2026-12-22 09:50:16 CST`；这两个服务状态均待可信主机指纹复核。
- 若旧网关确已停止、当前仅 Hub 调度器刷新，则不存在两个刷新器同时轮换同一 refresh token 的冲突；这一点同样待确认。

### 2.2 旧网关的续期机制（此前只读查看 `/opt/zhima-gateway/zhima_gateway.py`；主机身份未独立核验，待可信指纹复核）

- 后台 `_token_keeper` 线程每 **300 秒**循环一次；
- 对全局 session 和数据库里的每个上游 session，当 JWT 剩余有效期满足 `0 < exp - now < 1800`（即剩余不足 **30 分钟**）时调用 `try_refresh`；
- 刷新请求：`POST https://zhima.taiji.com.cn/agent/system/login/token/refresh`，JSON `{"refreshToken": rt}`，失败回退 `/exchange/token`；refresh token 若带 `Bearer ` 前缀会先剥离；
- 请求路径遇到 401/403 时，用 `_REFRESH_LOCK` 做去抖，最多刷新一次后重试原请求；
- 刷新成功后保存新的 access token 与轮换后的 refresh token。
- 只读查看旧网关 session 元数据：access JWT TTL 为 86400 秒、剩余约 3024 秒、`has_refresh_token=True`、`refreshed_at` 约在 23.2 小时前，符合“临近到期才刷新”的特征。

### 2.3 Hub 现有续期机制与旧网关的对应关系

| 旧 `zhima-gateway` 机制 | Hub 现有实现 | 对应位置 |
|---|---|---|
| `_token_keeper` 定时循环 | `HubScheduler` 每 30 分钟调用 `keepalive.maybe_run` | `backend/app/services/keepalive.py`、`scheduler.py` |
| 剩余 < 30 分钟才刷新 | 到期前 24 小时窗口内刷新（`REFRESH_WINDOW_SECONDS=24h`） | `keepalive.py` |
| `/agent/system/login/token/refresh`，`{"refreshToken": rt}`，回退 `/exchange/token`，剥离 `Bearer ` | `zhima_lane.refresh` / `arefresh`，使用同一组 `REFRESH_ENDPOINTS` 与同一 payload | `backend/app/services/zhima_lane.py` |
| 成功后保存 access/refresh token | `credentials.save_cli_tokens`：版本 +1、`auth_status=VALID`、清探针、审计 `auth.refresh`、写入新 JWT 的 `expires_at` | `backend/app/services/keepalive.py`、`credentials.py` |
| 请求 401/403 刷新一次后重试 | `_chat_with_zhima_refresh` 在网关流式/非流式路径刷新一次并重试，保留最近异步连接池/断开清理逻辑 | `backend/app/api/gateway.py` |
| 刷新失败/无 refresh token | 到期后置 `EXPIRED`，写 `AUTH_REQUIRED` 探针和中文 `safe_reason`，入队 `auth_expired` 通知 | `keepalive.py` |

**关键差异**：旧网关是“剩 30 分钟时刷新、每 5 分钟检查”，Hub 是“到期前 24 小时窗口内刷新、每 30 分钟检查”。由于芝麻 access JWT TTL 正好 86400 秒，Hub 每次扫描都会落在刷新窗口里，于是每 30 分钟轮换一次。这解释了为什么 `expires_at` 永远在约 24 小时后；这是更频繁但合法的刷新，不是失败。

### 2.4 Hub 线上数据库与日志观测

- 4 个启用中的芝麻账号全部 `auth_status=VALID`、`enabled=1`、`live_enabled=0`，原始 `auth_keepalive_at` 与刷新日志时间一致；
- 抽查时点 `expires_at=1797992419`、`updated_at=1797906019`，两者差值恰为 86400 秒；版本分别处于 61/49/38/3；
- 日志中可见 09:40:11–13 与 10:20:19 的 refresh HTTP 200 以及 `hub.keepalive refreshed zhima token uid=... version=...`（共 9 条 refresh 相关记录）；
- 审计表存在 `scheduler` 发起的 `auth.refresh`；
- `notification_outbox` 没有 `auth_expired` 记录，账号探针为空。

这些只读证据说明：**续期链路真实工作，用户看到的持续告警来自前端 72 小时预警阈值与 Hub 24 小时刷新窗口的叠加。**

## 3. 根因

1. **主因（展示层）**：`frontend/src/utils/status.ts` 的 `authorizationExpiry` 在 `diff <= 72h` 时无条件给出 warning。芝麻 token 经 Hub 定时刷新后有效期始终约 24 小时，因此必然触发 warning，页面长期显示“登录态将在约 24 小时后过期”。
2. **次因（状态语义缺失）**：`/api/v1/accounts/{id}/authorization/status` 只返回 `expires_at` 和 `auth_status`，没有告诉前端“这个健康凭据会被调度器自动续期”。前端无法区分“快到期的可自动续期凭据”和“马上要人工重新登录的凭据”。
3. **失败态展示缺口**：凭据已被后端标为 `EXPIRED` 时，旧的 `expires_at` 可能仍在未来；旧逻辑仍可能显示“将在 N 小时后过期”的温和 warning。本次一并改为失效态 danger / “需重新授权”。

## 4. 本次改动

### 4.1 后端

- `backend/app/services/credentials.py`
  - 新增 `AUTO_REFRESH_PLATFORMS = frozenset({"zhima_cn"})`（范围故意收窄，避免改变其他渠道提示）；
  - `session_status()` 新增 `auto_refresh` 字段：仅当 `format == CLI_AUTH`、`expires_at` 存在、平台为 `zhima_cn`、账号 `auth_status == VALID`、且外部元数据 `has_refresh_token` 为真时为 `true`。
  - 没有改变任何刷新/失效逻辑；刷新成功仍由既有 `save_cli_tokens` 更新加密凭据与 `expires_at`，刷新失败仍走既有 `EXPIRED` + 探针 + 通知流程。
- 状态接口 schema 新增字段向后兼容；旧前端忽略该字段即可。

### 4.2 前端

- `frontend/src/api/types.ts`：`AuthorizationStatus` 增加可选 `auto_refresh?: boolean`。
- `frontend/src/utils/status.ts`：`authorizationExpiry(expiresAt, now, autoRefresh=false)`：
  - `autoRefresh=true` 且未过期：muted `登录态自动续期（当前有效期至 ${at}）`；
  - 已过期：仍为 danger `登录态已过期（...），请重新登录`；
  - `autoRefresh=false`：原有 72 小时 warning / 过期 danger / 有效期至 muted 逻辑完全保留。
- `frontend/src/utils/accountVm.ts`：
  - 仅当 `status.auto_refresh === true`、账号 `authState === 'ACTIVE'`、且探针不是 `AUTH_REQUIRED` 时才降级为自动续期提示；
  - 当账号已进入 `REAUTH_REQUIRED` 时，即便旧 `expires_at` 在未来，到期提示也强制为 danger（优先保留已过期日期文案，否则显示“登录态已失效，请重新登录”）；
  - `authHint` 在失效时优先使用后端探针 `safe_reason`，保留“手机号登录”等真实原因。
- `frontend/src/components/accounts/AccountCard.vue`、`AccountTable.vue`：去掉写死的“授权到期 / 到期”前缀，避免出现“授权到期 登录态自动续期（…）”；其他渠道正文语义不变。

### 4.3 测试

- `tests/integration/test_zhima_refresh.py`
  - 短 TTL（600 秒）且带 refresh token：状态接口 `auto_refresh=true`；定时刷新成功后，同一接口返回新的 `expires_at`（同步新过期时间）且仍 `VALID`/`auto_refresh=true`；
  - 刷新失败（401）：仍为 `EXPIRED`、`AUTH_REQUIRED` 探针、中文 `safe_reason`、`auth_expired` outbox 与 `auto_refresh=false`；
  - 无 refresh token 过期：必须重新登录，`auto_refresh=false`；
  - 有 refresh token 但被移除：健康状态下也不再声称自动续期；
  - 其他渠道（WorkBuddy）即使有 refresh token 且状态 VALID，`auto_refresh=false`。
- `tests/contract/test_session_authorization.py`：状态字段集合加入 `auto_refresh` 并断言工作区会话为 false。
- `tests/contract/test_cli_authorization.py`：WorkBuddy CLI 登录态 `auto_refresh=false`。
- `frontend/tests/status.spec.ts`：自动续期正常/无 expires_at/已过期仍告警/不可续期渠道保留 warning 与 danger。
- `frontend/tests/accountVm.spec.ts`：短有效期自动续期、刷新失败保留需重新授权与探针原因、不可自动续期过期必须重新登录、其他渠道保持原有 72 小时警告。

## 5. 行为矩阵

| 场景 | 后端状态 | 前端展示 |
|---|---|---|
| 芝麻 VALID + 有 refresh token + 未过期（含 10 分钟短 TTL） | `auto_refresh=true` | muted “登录态自动续期（当前有效期至 …）”，不再持续催促登录 |
| 定时刷新成功 | `save_cli_tokens` 同步新 `expires_at`，仍 `VALID`/`auto_refresh=true` | 自动续期文案中的有效期同步更新 |
| 刷新失败 / refresh token 无效 | `EXPIRED`、`auto_refresh=false`、探针 `AUTH_REQUIRED` + 中文原因、`auth_expired` 通知 | `REAUTH_REQUIRED`、attention=true、danger 到期提示、`authHint` 显示后端真实原因 |
| 无 refresh token 且已过期 | `EXPIRED`、`auto_refresh=false` | 必须重新登录；不再声称自动续期 |
| 其他渠道（WorkBuddy/MiniMax/TRAE 等） | `auto_refresh=false` | 原有 72 小时 warning / 过期 danger / 有效期文案不回归 |

## 6. 测试与构建结果

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端定向测试 | `backend/.venv/Scripts/python.exe -m pytest ../tests/integration/test_zhima_refresh.py ../tests/contract/test_session_authorization.py ../tests/contract/test_cli_authorization.py -q` | **23 passed** |
| 后端全量测试 | `backend/.venv/Scripts/python.exe -m pytest -q` | **460 passed**, 1 warning（133.74s；基线 457 + 新增 3 个用例） |
| 前端全量测试 | `cd frontend && npm test` | **19 files / 176 tests passed** |
| 前端构建 | `cd frontend && npm run build` | **通过**：`vue-tsc --noEmit -p tsconfig.app.json && vite build`，280 modules，`✓ built in 1.27s` |

说明：

- 受当前 Windows 沙箱限制，后端测试写 `tests/.tmp` 与 Vitest/esbuild 子进程需临时提升权限到 full access；这是执行环境限制，不是测试失败。生产检查全程只读。
- 未对真实上游执行刷新压测；刷新链路测试使用 `httpx.MockTransport`，真实行为仅通过只读线上日志与数据库观测确认。
- 构建会重新生成 `frontend/dist`。该目录被 `frontend/.gitignore` 忽略但历史上有被跟踪的旧产物；仓库的 `scripts/deploy_server.py` 直接打包工作区 `frontend/dist`，因此交付时保留重建后的 `frontend/dist` 供部署使用。若走 git 提交，请确认 `frontend/dist` 的处理方式（强制纳入新产物或部署前统一重建），避免只提交旧 hash 的删除。

## 7. 上线与回滚建议（仅建议，本轮未执行）

### 上线

1. 部署前在本地再跑一次 `cd frontend && npm test && npm run build`，确认 `frontend/dist` 为最新产物；
2. 按现有流程由有权限的人执行 `update.cmd` / `python scripts\deploy_server.py`（重建镜像并重启 `hub` 容器）；无数据库 schema 变更、无数据迁移；
3. 部署后冒烟：
   - 4 个启用芝麻账号的 `/api/v1/accounts/{id}/authorization/status` 中 `auto_refresh=true`、`auth_status=VALID`；
   - 页面显示“登录态自动续期（当前有效期至 …）”，不再持续出现“约 24 小时后过期”的 warning；
   - 观察 30–60 分钟日志仍有 `hub.keepalive refreshed zhima token ...`，且 `notification_outbox` 无新的 `auth_expired`；
   - 故意只读确认 `zhima-gateway.service` 仍为 inactive/dead，不要同时启动两个刷新器。

### 回滚

- 仅回滚前端：恢复 `frontend/src` 改动并重新 `npm run build`；后端多出的 `auto_refresh` 字段会被旧前端忽略，无副作用。
- 回滚后端：恢复 `backend/app/services/credentials.py` 并重启 Hub；新前端收到的 `auto_refresh` 为 undefined，自动退回旧的 72 小时提示逻辑，不会崩溃。
- 不需要回滚数据库：本轮没有 schema 变化，也没有修改线上凭据或数据。

### 后续可选优化（本轮未改）

Hub 当前刷新窗口 24 小时等于 token TTL，导致每 30 分钟就轮换一次，显著频繁于旧网关的“剩 30 分钟才刷新”。这提供了很充足的失败重试余量，但会带来更多 refresh 调用和 refresh token 轮换。若后续观察到上游限流或希望降低刷新次数，可在保证至少多次重试的前提下把芝麻刷新窗口收窄到例如 2–4 小时，并保留失效告警逻辑；本轮为降低风险未调整刷新调度。

## 8. 只读检查与安全记录

- 线上 host key 原不在 `~/.ssh/known_hosts`；上一轮通过 `ssh-keyscan -t ed25519,rsa` 对 `62.234.114.23` 自采指纹后做 TOFU 固定，并用 paramiko `load_host_keys` + `RejectPolicy` 防止连接期间指纹变化：
  - RSA `SHA256:MAfr032xBSEkjVOsV6wXyvo6ZS0rg8//pOUqrhd/XBg`
  - ED25519 `SHA256:tQe5afS8DVCniZWyFQ4FL0VdbrJUg3XqTpEd4HcDwgM`
- **该自采指纹只防传输中变更，不等于独立可信的主机身份验证**；因为没有可信渠道核验过的指纹，本轮已暂停进一步 SSH，也停止扩大扫描范围。若后续需要复核 `zhima.service`/`zhima-gateway.service` 与旧网关启动路径，应先提供可信指纹或由有权限的人确认后再做有限查询。
- SSH 辅助脚本、命令片段与 known_hosts 临时目录已删除。
- 报告与聊天中不包含密码、完整 token/refreshToken、请求头、systemd `Environment=` 或完整手机号。
