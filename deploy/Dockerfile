# syntax=docker/dockerfile:1
# AI Credits Hub｜单镜像：Vue 构建产物 + FastAPI 运行时
# 目标：Linux x86_64/arm64，单 uvicorn worker，非 root，只读根文件系统，仅 /data 可写。

FROM node:22-slim AS webbuild
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai
WORKDIR /app

# 依赖先单独安装，利用层缓存；版本全部来自锁定文件
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
# 若 migrations 位于 app 外，此行保留兼容
COPY backend/app/migrations ./app/migrations
COPY --from=webbuild /build/dist ./app/static

RUN groupadd -g 10001 hub \
 && useradd -u 10001 -g 10001 -M -d /data -s /usr/sbin/nologin hub \
 && mkdir -p /data && chown 10001:10001 /data

USER 10001:10001
EXPOSE 8080
# 禁止 --reload；单进程避免多调度实例
ENTRYPOINT ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1", "--no-server-header"]
