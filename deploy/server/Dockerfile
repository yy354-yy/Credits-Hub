FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt

COPY app /app/app
COPY static /app/static

ENV HUB_DB_PATH=/data/hub.db \
    HUB_KEY_FILE=/secrets/hub_key \
    HUB_STATIC_DIR=/app/static \
    HUB_COOKIE_SECURE=false \
    HUB_SCHEDULER_ENABLED=true \
    HUB_INSTANCE_LOCK=true

EXPOSE 8898

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8898", "--workers", "1", "--no-access-log"]
