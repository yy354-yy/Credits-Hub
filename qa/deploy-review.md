# deploy/ 静态审查（Docker 未实测）

- 版本：v1｜2026-12-16｜额度验收
- 范围：`deploy/Dockerfile`、`deploy/compose.yml`、`deploy/env.example`、`README.md` §4（只读）
- 依据：`docs/08.md` §1–§5、`CONTRACT.md` §1/§2/§9、`docs/04.md` §1、`PROGRESS.md` M7
- 结论：**模板整体符合 docs/08 安全基线；Docker 镜像构建、Compose 实跑、容器资源曲线均未测**（本机无 Docker，见 `TEST-MATRIX.md` N04）。
- 关联：`qa/api/D01.md`（逐项清单）、矩阵 D01–D10。

> 本文件不能作为“镜像可用/容器已验证”的证据；只证明静态模板与文档一致性与风险。

## 1. 与 docs/08 §1 Compose 模板逐项对照

| 项 | docs/08 要求 | 实际 | 判定 |
|---|---|---|---|
| runtime 基础镜像 | python:3.12-slim | `python:3.12-slim` | PASS |
| 前端构建阶段 | node 构建后 copy 静态 | `node:22-slim` → `/build/dist` → `/app/app/static` | PASS |
| uid/gid | 10001 非 root | Dockerfile `USER 10001:10001`；compose 同 | PASS |
| 唯一可写路径 | /data | 卷 `./data:/data`；`read_only: true`；`/tmp` tmpfs 64m | PASS |
| 端口 | 127.0.0.1:8080 | `"127.0.0.1:8080:8080"` | PASS |
| LIVE 开关 | `HUB_LIVE_ENABLED=false` | compose 显式 false | PASS |
| 环境变量 | DB/KEY/PUBLIC_ORIGIN/STATIC/COOKIE/LOG | 全部出现；另有 TZ、HUB_SESSION_TTL（env.example） | PASS |
| secret | hub_key 只读文件 | `secrets:` + `/run/secrets/hub_key` | PASS |
| 权限强化 | cap_drop ALL / no-new-privileges | 均已配置 | PASS |
| 资源限制 | 768m / 1.5 CPU / pids 128 | 一致 | PASS |
| 停止宽限 | 40s | 一致 | PASS |
| 健康检查 | /health/ready 30s/5s/3 | 一致，另加 start_period 20s | PASS |
| 日志轮转 | json-file 5m×3 | 一致 | PASS |
| 入口 | uvicorn 单 worker，禁 reload | `--workers 1`，无 reload；`--no-server-header` | PASS |
| 镜像版本 | 锁定版本/digest | `credits-hub:1.0.0`；未锁 digest（模板阶段可接受） | 风险-低 |
| nginx 示例 | CONTRACT §1 要求 deploy/ 含 nginx 示例 | **deploy/ 中不存在 nginx 配置** | 风险-中 |

## 2. 与 CONTRACT 的一致性

| 契约点 | 要求 | 模板现状 | 判定 |
|---|---|---|---|
| §2 端口 | backend 8080 | 一致 | PASS |
| §2 静态资源 | `HUB_STATIC_DIR` 默认 `backend/app/static`，SPA fallback | 容器内 `/app/app/static`；Dockerfile 已拷贝 dist | PASS（fallback 需后端实现，D04/A07 验证） |
| §2 环境变量 | 7 个变量 | 全部存在；env.example 额外 HUB_SESSION_TTL | PASS |
| §3 Cookie | Secure 由 HUB_COOKIE_SECURE 控制 | 模板 false（本地/SSH 隧道），注释说明 HTTPS 后改 true | PASS（生产需手工改，D08 风险） |
| §0/§1 仅模拟 | LIVE 默认关、无真实请求 | `HUB_LIVE_ENABLED=false`；无真实平台 host（network_guard 静态扫描 0 命中） | PASS |
| §1 单 worker | 禁多 worker | `--workers 1` | PASS |
| §9 构建 | `npm ci && npm run build` → dist | Dockerfile 先 COPY lock 再 `npm ci --no-audit --no-fund`，再 build | PASS（前提：frontend/package-lock.json 存在，当前前端未完成） |

## 3. 发现与风险（只记录，不修改）

| # | 严重度 | 文件/位置 | 问题 | 影响 | 建议（交总控） |
|---|---|---|---|---|---|
| R1 | 中 | `README.md` §4 vs `compose.yml` | README 使用 `docker compose ... up -d --build`，但 compose 的 `build:` 被注释，只引用 `image: credits-hub:1.0.0` | 照 README 执行会尝试拉取不存在的镜像，不会构建 | README 改为先 `docker build -f deploy/Dockerfile -t credits-hub:1.0.0 .`，或启用 compose `build:` |
| R2 | 中 | `compose.yml` 相对路径 | 用 `-f deploy/compose.yml` 从项目根执行时，`./data`、`./secrets/hub_key` 相对 **deploy/** 解析；README 却在项目根创建 `data/`、`secrets/` | 数据/密钥落到 `deploy/data`、`deploy/secrets`，与 README 命令不一致，可能“密钥不存在”启动失败 | README 明确 `cd deploy` 后执行，或 compose 使用相对项目根的路径/环境变量；文档写清实际落点 |
| R3 | 低 | `deploy/Dockerfile` 24/26 行 | `COPY backend/app ./app` 后又 `COPY backend/app/migrations ./app/migrations` | 冗余；未来迁移目录若不在 app 下会掩盖问题 | 保留一条明确的 migrations 拷贝 |
| R4 | 中 | `deploy/` | 缺少 CONTRACT §1 要求的 nginx 示例（HTTPS 反代、`X-Forwarded-Proto/Host`、仅信任反代源 IP） | 生产接入 HTTPS 无模板，易配错 Origin/Secure cookie | 补 `deploy/nginx.conf.example`，标明 HUB_PUBLIC_ORIGIN 与 Secure 配套 |
| R5 | 低 | `deploy/env.example` | `HUB_STATIC_DIR=` 为空，与容器内固定 `/app/app/static` 不一致 | 本地 source env.example 时静态目录不生效（文档已说明走 Vite） | 注释说明“容器内固定值，本地可留空” |
| R6 | 低 | `compose.yml` | 未限制容器出网（无 internal network / egress 策略） | 模拟模式本不应出网；若代码缺陷可能外联 | 部署文档追加宿主防火墙/egress 限制建议；代码侧由 network_guard 与 T01/T14 证明 |
| R7 | 低 | `compose.yml` | `HUB_PUBLIC_ORIGIN=http://127.0.0.1:8080` 与 docs/08 模板的 https 示例不同 | 本地/SSH 隧道可用；生产需改 | README 已说明，保留但需在部署 Gate 检查 |
| R8 | 低 | `Dockerfile` | 基础镜像未锁 digest（仅 tag） | 供应链风险 | 发布 Gate 固定 digest（docs/08 已有要求） |

## 4. 未测项（不得写成 PASS）

| 项 | 原因 | 替代证据 |
|---|---|---|
| `docker compose config` | 本机无 Docker | YAML 人工解析 + 本文件逐项对照 |
| 镜像构建（node/python 阶段、npm ci、pip install） | 本机无 Docker；本轮禁止联网 | Dockerfile 静态审查；frontend/backend 本地构建另行验证 |
| `docker compose up -d` / `ps` / `logs` | 本机无 Docker | 本地 uvicorn 等价流程（D04/D07） |
| 容器 RSS/CPU（`docker stats`） | 本机无 Docker | 本地进程 RSS 采样（A06），明确标“非容器” |
| HTTPS 反代真实链路 | 无域名/TLS/反代 | D08 静态审查 + Secure cookie 属性单测 |
| 容器内 secret 实际可读性（uid 10001） | 无 Docker | 文档要求宿主确认权限；Compose 非 Swarm secret 默认 0444，应在实跑时验证 |

## 5. 复现命令（静态部分）

```powershell
cd C:/Users/Administrator/Documents/Codex/2026-12-15/https-tj-zhixueyun-com-exam-exam/outputs/AI-Credits-Hub
Get-Content deploy/Dockerfile
Get-Content deploy/compose.yml
Get-Content deploy/env.example
Select-String -Path README.md -Pattern 'docker compose'
python qa/scripts/network_guard.py --static   # 0 命中：deploy/backend/frontend 无真实平台 host
```

Docker 实跑命令（本机不执行，仅记录到部署 Gate）：

```bash
docker compose -f deploy/compose.yml config
docker compose -f deploy/compose.yml up -d
docker compose -f deploy/compose.yml ps
curl -fsS http://127.0.0.1:8080/health/ready
docker stats --no-stream
docker compose -f deploy/compose.yml logs --tail=100 hub
```
