# 服务器部署：62.234.154.114:8898（Docker）

> 2026-12-24：公网 IP 由 62.234.114.23 换为 62.234.154.114（芝麻风控拦旧出口 IP 后换 IP 重生）。
> `HUB_PUBLIC_ORIGIN` 与部署脚本目标已同步更新。

2026-12-18 由额度总控部署并验证。

## 结构

```
/opt/ai-credits-hub
├── app/            # 后端代码（backend/app）
├── static/         # 前端构建产物（frontend/dist）
├── requirements.txt
├── Dockerfile
├── start.sh        # 一键：build + 生成凭据密钥 + 起容器 + 查健康
├── data/           # hub.db（容器内 /data，挂载持久化）
├── secrets/        # hub_key（容器内 /secrets，0600）
└── build.log       # 上一次 start.sh 的输出
```

## 常用命令（服务器上）

容器生命周期由 systemd 单元 **`hub`** 管理（`deploy/server/hub.service`，`start.sh` 会自动安装并 `systemctl restart hub`）：

```bash
systemctl status hub      # 服务状态
systemctl restart hub     # 重启容器（约 2 秒）
systemctl stop hub        # 停止容器
systemctl start hub       # 启动容器
systemctl enable hub      # 已启用：开机自动拉起容器（2026-12-21 验证）
journalctl -u hub -n 50   # 服务启停记录（应用日志用下面的 docker logs）
```

```bash
cd /opt/ai-credits-hub

bash start.sh          # 首次/更新：重建镜像（仅 requirements 变化或首次）+ 重启 hub
bash start.sh logs     # 看应用日志（docker logs -f）
bash start.sh stop     # 停止并删除容器
docker ps | grep ai-credits-hub
curl -s http://127.0.0.1:8898/health/ready
```

> 2026-12-21 变更：容器不再用 `--restart unless-stopped`，改由 `hub.service`（`docker start/stop ai-credits-hub`）管理；
> 已实测 `systemctl stop/start/restart hub` 全循环，`is-active=active`、`is-enabled=enabled`、`/health/ready` 200。
> 远程更新仍用本机 `python scripts\deploy_server.py` 或双击 `update.cmd`（会一并上传新的 `hub.service`/`start.sh`）。

## 环境变量（见 Dockerfile / start.sh）

| 变量 | 值 | 说明 |
|---|---|---|
| `HUB_DB_PATH` | `/data/hub.db` | 挂载卷，重建容器不丢数据 |
| `HUB_KEY_FILE` | `/secrets/hub_key` | 凭据加密密钥；**丢了等于所有账号凭据失效**，需备份 |
| `HUB_STATIC_DIR` | `/app/static` | 前端产物 |
| `HUB_COOKIE_SECURE` | `false` | 无 HTTPS，必须 false |
| `HUB_PUBLIC_ORIGIN` | `http://62.234.154.114:8898` | CSRF/CORS 同源基准 |
| `HUB_LIVE_ENABLED` | `true` | 真实平台调用总开关 |
| `HUB_SCHEDULER_ENABLED` | `true` | 每日签到排程 |

## 已做的验证（本机执行）

- 容器 `Up`，`0.0.0.0:8898->8898/tcp`，由 `hub.service`（systemd，enabled）管理，`--restart no`；
- `GET /health/ready` → `{"status":"ready","schema_version":7,"live_enabled":true}`；
- `POST /api/v1/auth/login`（admin）→ 200；
- `GET /` → 200（前端已挂载）；
- 外网 `http://62.234.114.23:8898/health/ready` → 200（2026-12-18 安全组放行后复查）。

## 未测 / 需注意

- 数据库是**全新空库**，账号需要在这台服务器上重新登录；若要搬本机账号，需同时上传 `data/hub.db` 与 `secrets/hub_key`（两者必须配对）。
- 同机其他服务：`learning-workspace`（5177）、`zhima-gateway`（8899）未改动。
