#!/usr/bin/env bash
# AI Credits Hub 一键启动（Docker，端口 8898）
# 用法：bash start.sh          启动/更新
#       bash start.sh logs     看日志
#       bash start.sh stop     停止并删除容器
# 容器生命周期由 systemd 单元 hub 管理：
#       systemctl start|stop|restart|status hub
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
NAME=ai-credits-hub
PORT=8898

case "${1:-up}" in
  stop)
    systemctl stop hub >/dev/null 2>&1 || true
    docker stop -t 30 "$NAME" >/dev/null 2>&1 || true
    docker rm -f "$NAME" 2>/dev/null || true
    echo "stopped"
    exit 0
    ;;
  logs)
    docker logs -f --tail 100 "$NAME"
    exit 0
    ;;
esac

mkdir -p data secrets

# 镜像只在「没有镜像」或「requirements.txt 变了」时重建；
# 之后 app/ 与 static/ 直接挂载宿主机目录，换代码只要重启容器（约 2 秒）。
REQ_SUM="$(sha256sum requirements.txt | awk '{print $1}')"
NEED_BUILD=0
if ! docker image inspect ai-credits-hub:local >/dev/null 2>&1; then
  NEED_BUILD=1
elif [ ! -f .req.sha256 ] || [ "$(cat .req.sha256)" != "$REQ_SUM" ]; then
  NEED_BUILD=1
fi
if [ "$NEED_BUILD" = "1" ]; then
  echo "building image (first time or requirements changed)..."
  docker build -t ai-credits-hub:local .
  echo "$REQ_SUM" > .req.sha256
else
  echo "image up to date, skip build"
fi

if [ ! -s secrets/hub_key ]; then
  echo "generating credential key..."
  docker run --rm -v "$DIR/secrets:/secrets" --entrypoint python ai-credits-hub:local \
    -m app.cli gen-key --out /secrets/hub_key
fi

# 更新容器前先优雅停止旧容器（由 hub.service 执行 docker stop -t 30）。
if [ -f /etc/systemd/system/hub.service ]; then
  systemctl stop hub >/dev/null 2>&1 || true
fi
docker stop -t 30 "$NAME" >/dev/null 2>&1 || true
docker rm -f "$NAME" 2>/dev/null || true

# 强删旧容器会在库里留下单实例锁；此时已无容器在用该库，直接清掉
if [ -s data/hub.db ]; then
  docker run --rm -v "$DIR/data:/data" --entrypoint python ai-credits-hub:local -c \
    "import sqlite3;c=sqlite3.connect('/data/hub.db');c.execute('delete from settings where key=?',('instance_lock',));c.commit()" \
    || echo "warn: 单实例锁清理失败，请手动检查"
fi

# 容器生命周期交给 systemd（单元名 hub）：systemctl start|stop|restart|status hub
# 用 docker create（不自动启动），由下面的 systemctl restart hub 拉起。
docker create --name "$NAME" \
  --restart no \
  --log-driver json-file \
  --log-opt max-size=10m \
  --log-opt max-file=5 \
  --memory=768m \
  --memory-swap=768m \
  --cpus=1.5 \
  --pids-limit=128 \
  --health-cmd "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8898/health/ready', timeout=3).read()\"" \
  --health-interval=30s \
  --health-timeout=5s \
  --health-retries=3 \
  --health-start-period=20s \
  -p "$PORT:8898" \
  -v "$DIR/data:/data" \
  -v "$DIR/secrets:/secrets" \
  -v "$DIR/app:/app/app:ro" \
  -v "$DIR/static:/app/static:ro" \
  -e HUB_DB_PATH=/data/hub.db \
  -e HUB_KEY_FILE=/secrets/hub_key \
  -e HUB_STATIC_DIR=/app/static \
  -e HUB_PUBLIC_ORIGIN="http://62.234.154.114:$PORT" \
  -e HUB_COOKIE_SECURE=false \
  -e HUB_LIVE_ENABLED=true \
  -e HUB_SCHEDULER_ENABLED=true \
  -e HUB_EXECUTOR_CONCURRENCY=4 \
  -e HUB_ZHIMA_PROXY="${HUB_ZHIMA_PROXY:-http://172.17.0.1:17890}" \
  -e TZ=Asia/Shanghai \
  ai-credits-hub:local

# 安装/刷新 systemd 单元 hub.service，并统一由 systemctl 管理
if [ -f "$DIR/hub.service" ] && [ -d /etc/systemd/system ]; then
  install -m 644 "$DIR/hub.service" /etc/systemd/system/hub.service
  systemctl daemon-reload
  systemctl enable hub >/dev/null 2>&1 || true
  systemctl restart hub
  echo "systemctl: $(systemctl is-active hub) (unit: hub)"
else
  echo "warn: 未找到 hub.service，退回 docker start"
  docker start "$NAME"
fi

sleep 4
docker ps --filter "name=$NAME" --format '{{.Names}} {{.Status}} {{.Ports}}'
echo "health:"
curl -s "http://127.0.0.1:$PORT/health/ready" || true
echo
echo "done: http://62.234.154.114:$PORT  (systemctl status hub | journalctl -u hub)"
