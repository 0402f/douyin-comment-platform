FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000


FROM base AS api

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM base AS worker

# 浏览器兜底通道依赖 Chromium，只有 worker 镜像需要安装
RUN playwright install --with-deps chromium

CMD ["celery", "-A", "app.workers.celery_app.celery_app", "worker", "-l", "info", "-c", "2"]
