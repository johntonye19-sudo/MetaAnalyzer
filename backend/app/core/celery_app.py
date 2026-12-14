from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "metaanalyzer",
    broker=settings.redis_url,
    include=["app.investigations.tasks"],
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    result_serializer="json",
    task_ignore_result=True,
)
