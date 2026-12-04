from celery import Celery
from celery.schedules import crontab

from app.config import settings

celery_app = Celery("hiremind", broker=settings.redis_url, backend=settings.redis_url,
                    include=["app.workers.tasks"])

celery_app.conf.update(
    timezone="Asia/Kolkata",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "refresh-jobs-every-6h": {"task": "refresh_jobs", "schedule": crontab(minute=0, hour="*/6")},
        "retrain-ranker-nightly": {"task": "train_ranker", "schedule": crontab(minute=30, hour=3)},
    },
)
