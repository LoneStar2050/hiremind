"""Load / refresh jobs right now without waiting for Celery beat.  Run:  python -m scripts.refresh_now"""
import asyncio
import logging

from app.workers.ingest import refresh_jobs

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(asyncio.run(refresh_jobs()))
