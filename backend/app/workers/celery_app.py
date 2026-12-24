from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "douyin_comment",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.crawl_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
)
