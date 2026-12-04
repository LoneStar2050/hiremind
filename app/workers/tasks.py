import asyncio

from app.config import settings
from app.workers.celery_app import celery_app


@celery_app.task(name="refresh_jobs")
def refresh_jobs_task():
    from app.workers.ingest import refresh_jobs
    return asyncio.run(refresh_jobs())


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
