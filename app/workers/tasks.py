import asyncio

from celery.signals import worker_ready

from app.config import settings
from app.workers.celery_app import celery_app


@worker_ready.connect
def check_index_on_startup(**kwargs):
    refresh_jobs_task.delay(only_if_stale=True)


@celery_app.task(name="refresh_jobs")
def refresh_jobs_task(only_if_stale=False):
    from app.workers.ingest import refresh_jobs
    return asyncio.run(refresh_jobs(only_if_stale=only_if_stale))


@celery_app.task(name="train_ranker")
def train_ranker_task():
    from app.db import make_worker_sessionmaker
    from app.search.ltr import load_training_frame, train_ranker

    async def _load():
        engine, Session = make_worker_sessionmaker()
        try:
            return await load_training_frame(Session)
        finally:
            await engine.dispose()

    return train_ranker(asyncio.run(_load()), settings.ranker_path)
