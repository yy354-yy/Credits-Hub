# AI Credits Hub

个人自有合法账户的 **AI 额度与签到管理中心**（单机可常驻，2C2G 即可）。当前交付定位是**真实执行**：没有模拟数据、没有模拟路由，`job.mode` 只保留 `LIVE`；未接入的平台一律明示“未接入”，不会伪造成功或假余额。

- 需求与设计依据：`docs/01.md`–`docs/10.md`（只读）
- 冻结接口：`CONTRACT.md`（v3.x，含增量附件）
- 进度与未测项：`PROGRESS.md`；本次交付证据：`EVIDENCE-M21.md`
- 禁止项：`BANLIST.md`；第三方代码署名：`NOTICE`

## 1. 现在能做什么

| 能做 | 不能做（如实声明） |
|---|---|
| 单管理员登录、会话/CSRF、凭据 AES/Fernet 加密入库 | 绕过任何平台风控、伪造设备、代过验证码 |
| **WorkBuddy CN 真实登录（扫码）、真实签到、真实余额** | 未接入平台的签到/余额 |
| 排队任务**入队即执行**（点击后约 0.1s 进入运行态） | 多实例横向扩展（单实例锁保护，设计为单 worker） |
| 手动 / 定时签到，余额快照，执行记录与状态机 | 自动补签历史漏签 |
| 首页总览、账号与供应商目录、调度、记录、设置 | Docker 镜像与 72h 续航（本机无环境，未测） |
| 通知 outbox（模板，未接外发通道） | 对外发送邮件/Webhook |
| 明暗双主题 + ⌘K/Ctrl+K 命令面板 + 可折叠侧栏（Chronicle 设计系统，2026-12-18 改造） | 像素级视觉比对、非 Chromium 浏览器（未测） |

## 2. 目录

```
backend/     FastAPI + SQLite（单 worker），迁移在 backend/app/migrations
frontend/    Vue3 + TS + Vite，供应商驱动的控制台（Chronicle 设计系统：双主题/⌘K/可折叠外壳）
tests/       pytest：unit / contract / integration / fixtures（由 backend/pytest.ini 指向）
qa/          验收矩阵、证据与报告（qa/ 只读，不参与构建）
deploy/      Dockerfile / compose.yml / nginx.conf.example（模板，未实测）
scripts/     本地运行与验证脚本（run_local.ps1、smoke_m21.py、measure_job.py）
docs/        原始需求，只读
dispatch/    派单存档与冻结契约附件
```

## 3. 供应商与登录方式

`GET /api/v1/platforms` 返回每个平台的 `login_methods` 与 `capabilities`，前端据此渲染登录入口——平台不支持的方式不会出现在界面上。

| 平台 | 登录方式 | 状态 | 说明 |
|---|---|---|---|
| WorkBuddy CN (`workbuddy_cn`) | `QR` 扫码 | **已实测** | 官方 plugin auth：取 state → 展示授权页 → 轮询 token → 加密入库；约 28 天有效，到期前自动 refresh，12153 判失效 |
| TRAE CN (`trae_cn`) | `IMPORT` 导入登录态 | 接口已实现，**真实调用未测** | `api.trae.cn` 的签到状态/领取；续期需桌面端私钥签名的 `DeviceProof`，服务器无法独立登录，缺私钥时明确失败、不假装成功 |
| Qoder CN (`qoder_cn`) | `PAT` / `IMPORT` | **登录 + 签到状态 + 余额已实测**（真实 PAT） | 令牌在账号后台「服务集成」页创建（`https://qoder.cn/account/integrations`，添加账号的抽屉里有跳转按钮和步骤）；`openapi.qoder.com.cn` 先做 jobToken 交换，再用 SASH 头访问 campaigns/usage。余额读 `GET /sash/api/v2/me/usage` 的 `qoderUsage.userQuota`（`total/used/remaining`，单位 credits，一手实测，所以 `completeness=EXACT`）；体验版账号 `total=0` 是平台规则不是故障 |
| MiniMax Code (`minimax_cn`) | `DEVICE_CODE` 设备码 / `IMPORT` | **设备码登录 + 签到 + 余额已实测** | 走标准 OAuth 设备码（PKCE S256）+ Bearer 业务接口，**不需要** `yy`/`x-signature` 签名；`signin/status` 查今日是否已签，`signin/claim` 真实领取（`claim_result=2` → 已签到）；余额读 `commerce/get_membership_info`（`remaining` 为剩余积分，不编总量） |
| MiniMax Code International (`minimax_intl`) | `DEVICE_CODE` 网页授权 / `IMPORT` 导入 | **设备码登录可跳转授权页**；签到状态可读，领取/余额待实测 | 设备码走 `account.minimax.io/oauth2/device/code`，页面给「打开官方授权页」+ 一次性验证码，浏览器确认后自动完成登录；业务主机 `agent.minimax.io`，业务 API 只有 `/minimax-cloud/api/v1/*`（没有 user/profile，账号标识从 `credit/details` 取）。`minimaxi.com` 是**国内站**账号域，国际版不能指过去；签到时区用 `timezone_id`；`CHECKIN_CLAIM`/`BALANCE_READ` 未声明，页面不会给假按钮 |
| Qoder International (`qoder_intl`) | `PAT` / `IMPORT` | 接口已实现，**真实调用未测** | 复用国内版流程（含余额路径），主机换成 `openapi.qoder.sh`（实测 `/api/v1/userinfo`、`/sash/api/v1/me/campaigns` 回 `401 TOKEN_INVALID`，说明路由存在）；`IMPORT` 收的是同一个 PAT。国际版令牌页面地址没核实过，抽屉里只给步骤、不给跳转链接 |
| 讯飞星火 (`xfyun`) | `IMPORT`（APIPassword） | 接口已实现；**余额字段未经真实账号验证** | `spark-api-open.xf-yun.com`：`/v1/models` 校验口令、`/v1/user/balance` 读余额（解析保守，认不出就报「未知字段」而不是编数字，`completeness=PARTIAL`）；没有签到接口。**要的是 APIPassword 不是 APIKey**：控制台「星火认知大模型 → 对应版本页 → HTTP 服务接口认证信息」里的整串口令；只看到 APIKey / APISecret（那是 WebSocket 的 HMAC 那套）就按官方格式用英文冒号拼成 `APIKey:APISecret`，JSON 写 `{"api_key":"…","api_secret":"…"}` 也能自动拼 |
| 商汤日日新 (`sensenova`) | `IMPORT`（AK/SK 或 API Key） | 接口已实现，**真实调用未测** | `api.sensenova.cn`：`/v1/llm/models` 校验（AK/SK 走官方 HS256 JWT）；没有公开的余额/签到契约，所以只有 `VALIDATE` |
| Loomy (`loomy`) / Raccoon (`raccoon`) / ZCode (`zcode`) / Cline (`cline`) / Gemini (`gemini`) | — | **未接入**（目录可见，能力为空） | 方案文件只给到函数名/路径，HTTP 参数、奖励周期或客户端身份未核实，接入前不编造接口 |
| 其余 4 个平台 | `[]` | 未接入 | 保持清单可见，`live_enabled=0`，不会出现登录按钮 |

> TRAE / Qoder 本机没有安装客户端、也没有账号凭据，只能做到“按公开协议写到位 + 桩响应测试”，**真实调用未测**；拿到凭据后再补测并在 `EVIDENCE-M21.md` 更新。MiniMax 走的是标准设备码 + Bearer，不复制第三方客户端签名；`CHECKIN_CLAIM` 已于 M21h 声明（领取请求发到 `signin/claim`），首次真实领取待下一次未签到时验证。

## 4. 多用户 + 内置网关（M22）

Hub 现在既是额度/签到控制台，也是自己的 **OpenAI / Anthropic 兼容网关**，芝麻原网关的功能已全部并入这里，
不再需要单独跑 `zhima_gateway.py`。

- **登录口只有 Hub 一个**：`users` 表 + `user_sessions`，argon2 口令。管理员（`role=admin`）能管所有用户，
  普通用户只看得到自己的账号、自己的 Key、自己的调用记录。
- **账号归属**：`accounts.owner_user_id`。为空＝共享账号（管理员建的，谁都能借用）；非空＝私有账号
  （普通用户自己登录的）。普通用户扫码/设备码登录成功后自动认领新建账号，绝不抢占别人的。
- **网关 Key**：`sk-hub-…`，绑用户 + 通道白名单 + 每分钟/每日限额。创建响应里给一次明文，同时把完整 Key
  加密存进 `gateway_keys.key_secret`（Fernet 信封），所以忘了也能在列表里点「复制」再取回；升级前只存了
  sha256 的旧 Key 显示「仅前缀」，点「重建」换一个新值即可。**库里没有明文**，读回需要 `secrets/hub_key`。
- **通道**：`workbuddy`（CodeBuddy 积分）、`minimax`（MiniMax Code 积分）、`zhima`（芝麻 Copilot，
  手机号+短信验证码登录）。命中哪个账号就花哪个账号的真实余额，不另记账。
- **转发面**（不认 Cookie，只认 Key）：

```bash
curl http://127.0.0.1:8080/v1/chat/completions \
  -H "Authorization: Bearer sk-hub-xxxx" -H "Content-Type: application/json" \
  -d '{"model":"wb/auto","messages":[{"role":"user","content":"你好"}]}'
```

`model` 写 `通道/模型`：`wb/auto`、`mm/MiniMax-M3.1-Flash`、`zm/<上游模型>`。
`/v1/messages` 是同一套通道的 Anthropic 形态（Claude Code、Codex 之类直接改 base URL 即可）。

> **图片/多模态**：网关不拦图片。OpenAI 形态的 `messages` 原样转给上游；Anthropic 形态的 `image` block
> 会转成 `image_url`（MiniMax 通道反向转成 Anthropic `image` block），不会静默丢掉。
>
> 2026-12-18 逐通道实测（同一张纯色 PNG，问「这张图什么颜色」）：
>
> | 模型 | 能读图？ | 说明 |
> |---|---|---|
> | `wb/deepseek-v4.1-flash` | ✅ 答「黄色」 | 同一个模型，走 CodeBuddy 就带视觉 |
> | `wb/deepseek-v4-pro` | ✅ | 同上 |
> | `wb/hy4` | ✅ | 同上 |
> | `mm/MiniMax-M3.1-Flash` | ✅ 答「橄榄绿」 | Anthropic 线，网关已把 `image_url` 转成 image block |
> | `zm/qwen4-35b-a3b` | ✅ 答「红色 / 蓝色 / 绿色」 | 芝麻目录里 `supportsVision=1`，走兼容层 |
> | `zm/deepseek-v4.1-flash` | ✅ 答「黄色 / 紫色」 | 兼容层会回 `code 1021`；网关自动改走芝麻的会话式接口 `/ai-api`，见下 |
>
> **芝麻的两种接口（2026-12-18 查清）**：
>
> * `/copilot/v1/chat/completions`（OpenAI 兼容层）—— 文本走这条，快；但它按目录里的
>   `supportsVision` 拦图，`deepseek-v4.1-flash` 是 `supportsVision=0`，发图直接 `code 1021`，
>   **图都不取**就拒绝。
> * `/ai-api/*`（芝麻网页版自用的会话式 agent 运行时）—— 流程是
>   `POST /ai-api/sessions` 建会话 → `POST /ai-api/session/upload` 把图传进会话工作区 →
>   `POST /ai-api/chat`（`{sessionId, input, inputResources, eventType, stream, llmModelId}`）→
>   SSE 事件流（`run_start` / `update.agent_message_chunk` / `ended`）。harness 在内部用
>   `view_image` 工具读图，所以 `supportsVision=0` 的 deepseek 也能答出图里的颜色。
>
> 因此网关的规则是：**带图的请求，`supportsVision=1` 的模型仍走兼容层（快、便宜）；
> 非视觉模型在没有 tools 时自动改走 `/ai-api`**，对外依旧是 OpenAI 的 `image_url` 入参和 SSE 出参，调用方无感。
> 这条路每次请求会建一个会话（芝麻侧有工作区），网关在该轮结束后尽力删除会话；
> 延迟高于纯文本（agent 运行时含工具调用），所以只对带图的请求启用。
>
> **带图又带工具时（多级兜底）**：最终回复仍由用户请求的模型返回（通常为 `deepseek-v4.1-flash`），
> 只把图片识别这一步按下面顺序兜底：
>
> 1. `qwen4-35b-a3b` 走兼容层直接看图（优先，单次调用）；
> 2. `qwen4-35b-a3b` 走 `/ai-api` 会话工作区（内部 `view_image`）；
> 3. 用户请求的原模型走 `/ai-api`（内部 `view_image`，当前 deepseek 路径）。
>
> 识别阶段只发送固定的视觉提取提示词，不把客户端 system prompt / tools / 业务问题混入视觉模型；
> 同一张图片按内容去重。拿到图片说明后，网关移除原请求中的图片块，把说明注入系统上下文，
> 再带着原始 `tools`、`tool_choice`、`tool_calls` 和工具结果历史调用原模型。
> 这样 `deepseek-v4.1-flash` 既保留读图能力，又不会丢掉当前工作区的工具调用；
> `qwen4-35b-a3b` 这类视觉模型仍可直接走兼容层。
>
> **流式收尾（2026-12-18 踩坑）**：芝麻 `/ai-api` 的事件流里没有 OpenAI 意义上的
> `finish_reason`，如果原样转成「若干 content 块 + `[DONE]`」，客户端（pi-ai / DSH / 各家 SDK）
> 会判 `Stream ended without finish_reason` 并把已经收到的正文整个当失败、自动重试。
> 现在两条路的流都保证三件事：首块带 `role: assistant`、末块带 `finish_reason: "stop"`
> （上游自己给了就沿用，没给就网关补）、中途出错改用 `{"error":{…}}` 事件收尾而不是硬断连。

> **账号池（2026-12-18 改）**：同一平台下登录多个账号时，网关**按「最久没用 → 用得最少」轮转**，
> 不再像以前那样只压在 `updated_at` 最新的那一个上。池里只收 `enabled=1 AND auth_status='VALID'`
> 的账号（自己的优先，其次共享）；上游回 401/402/403/408/409/429/5xx 就换池子里的下一个
> （一次请求最多试 3 个账号），401 还会把那个账号标成 `EXPIRED` 退出池子，避免每次都白试一轮。
> 响应头 `X-Hub-Account` 告诉你这次实际用了哪个账号；**API 网关**页的「通道状态」卡片里
> 每个通道下面直接列出池内账号的调用次数与累计 Tokens，轮转是否生效一眼可见。
>
> **用量与余额的账**：扣的是账号在上游的真实余额，但**账本记在 Hub 自己的 `gateway_usage` 里** ——
> 每次调用一条流水（`channel / account_id / model / status / tokens_in / tokens_out / stream`），
> 流式请求也一样。上游余额（`balance_snapshots`，按账号、带单位，不跨单位相加）只是**快照对照**；
> 要知道某个账号这阵子被用了多少，看 `gateway_usage` 的累计值，不看余额差值。
> 2026-12-18 之前流式流水一律记 0 token：芝麻兼容层把 `usage` 写死成 0，流式转发也没有采 `usage`。
> 现在三处都采真实值 —— 上游 SSE 里的 `usage`（OpenAI 形 `prompt/completion_tokens`，
> Anthropic 形 `input/output_tokens`）会被嗅探后落库；带图走 `/ai-api` 的那条用 `context_usage`
> 的 `usedTokens`（会话上下文口径，含系统提示与工具描述，比兼容层的 prompt 计数大，属正常）。

界面上：侧栏 **网关** 分组是四个菜单 ——
**API 网关**（通道可用性 + 密钥管理，含「复制 / 重建」）、
**调用记录**（逐条明细，固定一页 10 条，可按通道/结果/日期筛）、
**调用统计**（本日按小时、本周/本月/指定日期按天，成功率、按通道与按模型聚合、积分通道的剩余与消耗）、
**ZM调用统计**（旧芝麻网关「网关监控」原样搬过来：8 个总览数字 + 今日排行 + 按手机号的明细，支持完整号或 `133****0630` 筛选）、
**接入指南**（Claude Code、Codex CLI、Cursor/Cline、Cherry Studio、Python/Node SDK 的填法）；
**任务管理** 分组是 **签到配置**（勾选哪几个账号几点自动签到，芝麻这种没有签到的平台不出现）与 **执行记录**；
**供应商 → 芝麻 Copilot → 添加账号** 就是手机号 + 短信验证码登录（和 WorkBuddy 扫码、MiniMax 设备码在同一条登录流程里）；
**用户管理**（仅管理员）建人/改角色/重置口令。

## 5. 本地运行（Windows 一键）

```powershell
cd <项目根>
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1
# 打开 http://127.0.0.1:8080 ，账号 admin / password123（仅本机库）
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1 -Stop
```

- 数据在 `data/hub.db`，密钥 `secrets/hub_key`，日志 `data/server.out.log` / `data/server.err.log`。
- `-Reset` 会删除库、密钥与日志后重建；只影响本机数据。
- 真实执行需 `HUB_LIVE_ENABLED=true`；沙箱/演示环境保持 false 时，真实平台请求会被拒绝，而不是偷偷模拟。
- 直接跑后端（Linux/服务器）：

```bash
cd backend
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m app.cli gen-key --out ../secrets/hub_key
export HUB_KEY_FILE=$PWD/../secrets/hub_key HUB_DB_PATH=$PWD/../data/hub.db HUB_LIVE_ENABLED=true
python -m app.cli init-admin --username admin
python -m app.cli migrate                # 建表并写入 8 个平台清单，不建任何账号
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --workers 1
```

前端开发：`cd frontend && npm ci && npm run dev`（`/api`、`/health` 代理到 8080）。生产静态：`npm run build` 后由 `HUB_STATIC_DIR=frontend/dist` 挂载，FastAPI 做 SPA fallback。运行期不需要 Node，也不需要 Nginx。

## 6. 验证

```bash
# 后端
cd backend && python -m pytest -q

# 前端
cd frontend && npm run test && npm run build

# 交付冒烟（真实实例，只读为主）
python scripts/smoke_m21.py --base http://127.0.0.1:8080

# 及时执行计时
python scripts/measure_job.py --base http://127.0.0.1:8080
```

`smoke_m21.py` 覆盖：健康、登录/CSRF、平台清单与 `login_methods`、`SIMULATION` 必须 422、汇总计数类型与自洽、余额字符串与单位、读接口无 token 字段。

## 7. 服务器上线（无 HTTPS / 无 Nginx）

只内网或自己用的话，不需要 Nginx，也不需要证书：uvicorn 同时发 API 和前端静态文件。

**6.1 Python 版本**：需要 **3.9+**（依赖 pydantic 2 / uvicorn 0.55 / `zoneinfo`），代码用 3.12 验证、3.14 实跑。**CentOS 7 自带的 3.6.8 不行**，用 Miniconda 装一个干净的 3.12，不碰系统 Python：

```bash
curl -fsSLO https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh
bash Miniconda3-latest-Linux-x86_64.sh -b -p /opt/miniconda3
source /opt/miniconda3/etc/profile.d/conda.sh
conda create -y -n hub python=3.12 && conda activate hub
pip install -r backend/requirements.txt
```

**6.2 拷东西**：`backend/`、`frontend/dist/`、`scripts/`，加上 `data/` 与 `secrets/hub_key`（**换机必须原样带密钥，否则旧凭据解不开**）。

**6.3 启动**

```bash
export HUB_DB_PATH=$PWD/data/hub.db \
       HUB_KEY_FILE=$PWD/secrets/hub_key \
       HUB_STATIC_DIR=$PWD/frontend/dist \
       HUB_LIVE_ENABLED=true \
       HUB_COOKIE_SECURE=false \
       HUB_PUBLIC_ORIGIN=http://<服务器IP>:8080
cd backend && python -m uvicorn app.main:app --host 0.0.0.0 --port 8080 --workers 1
```

首次是空库，先建密钥和管理员（各跑一次）：

```bash
cd backend
python -m app.cli gen-key --out ../secrets/hub_key
python -m app.cli init-admin --username admin
```

**6.4 无 HTTPS 时的两个必设**：`HUB_COOKIE_SECURE=false`（否则浏览器不存登录态）、`HUB_PUBLIC_ORIGIN=http://<IP>:8080`。明文 HTTP 下 cookie 可被同网段嗅探，**只建议内网或有防火墙的机器**；要外网就加一层 HTTPS 反代（Nginx/Caddy）并把 `HUB_COOKIE_SECURE=true`。

**6.5 常驻（可选）**：`nohup ... > data/server.out.log 2>&1 &` 够用；要开机自启再配 systemd（`deploy/` 有模板）。

## 8. Docker（模板，本机未实测）

本机没有 Docker，`deploy/` 下是静态审查过的模板，未构建、未运行：

```bash
mkdir -p data secrets
python -c "from cryptography.fernet import Fernet;open('secrets/hub_key','wb').write(Fernet.generate_key())"
chmod 600 secrets/hub_key && chown 10001:10001 data && chmod 700 data
docker compose -f deploy/compose.yml --env-file deploy/env.example up -d --build
python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8080/health/ready').read())"
docker compose -f deploy/compose.yml exec hub python -m app.cli init-admin --username admin
```

容器：uid 10001、只读根文件系统、`cap_drop: ALL`、`no-new-privileges`、768MiB/1.5CPU、pids 128、单 worker。默认只听 `127.0.0.1:8080`；远程访问 `ssh -L 8080:127.0.0.1:8080`。HTTPS 用宿主 Nginx/Caddy 终止，设 `HUB_COOKIE_SECURE=true` 与真实 `HUB_PUBLIC_ORIGIN`（`deploy/nginx.conf.example` 模板未实测）。

## 9. 安全边界（必须遵守）

见 `BANLIST.md`：不接收密码/验证码，不伪造设备，不绕过风控，不自动补签，不把 200 或余额变化当成功，不记录 token 与原始响应，不部署推送。日志只保留 trace、状态码、错误枚举与耗时；凭据只进加密库。

## 10. 未测项（如实声明）

- TRAE CN / Qoder CN / MiniMax Code 的真实登录、签到、余额：本机无客户端与凭据，**未测**。
- Docker 镜像构建/运行/资源曲线：本机无 Docker，未测。
- 72 小时连续运行与 2C2G 实测：未测。
- HTTPS 反代、真实域名、邮件/Webhook 外发：未测（模板已给）。
- 移动端真机：仅有浏览器视口测试。
- 第三方代码许可与源码 commit SHA 固定：见 `NOTICE` 与 `EVIDENCE-M0.md`。
