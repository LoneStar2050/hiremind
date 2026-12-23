"""Incremental index updates - nothing is ever re-indexed from scratch.

new job          -> insert + embed
edited job       -> content hash changed -> update + re-embed
unchanged job    -> only bump last_seen_at
missing from feeds for job_stale_days -> marked inactive (hidden from search)
inactive for job_ttl_days and nobody tracking it -> deleted
"""
import asyncio
import hashlib
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import delete, exists, func, select, update

from app.config import settings
from app.db import make_worker_sessionmaker
from app.embeddings import embed
from app.extraction import extract_job
from app.models import Application, Job
from app.skills import extract_skills_from_text
from app.workers.forms import refresh_forms
from app.workers.scrapers import SCRAPERS, Posting

log = logging.getLogger(__name__)

REFRESH_LOCK_ID = 7_401_001  # arbitrary, but must be unique among this database's advisory locks


def content_hash(p: Posting) -> str:
    return hashlib.sha256(f"{p.title}|{p.company}|{p.location}|{p.description}".encode()).hexdigest()


def job_text(job: Job) -> str:
    return (f"{job.title} at {job.company or ''}. {job.location or ''}. "
            f"Skills: {', '.join(job.required_skills or job.tags or [])}. {(job.description or '')[:2000]}")


async def upsert_postings(session, postings: list[Posting], stats: Counter) -> None:
    if not postings:
        return
    by_key = {(p.source, p.source_id): p for p in postings}  # de-duplicate within the batch
    source = postings[0].source
    existing = {j.source_id: j for j in (await session.scalars(
        select(Job).where(Job.source == source, Job.source_id.in_([k[1] for k in by_key])))).all()}

    now = datetime.now(timezone.utc)
    to_embed: list[Job] = []
    for (_, sid), p in by_key.items():
        h = content_hash(p)
        job = existing.get(sid)
        if job is None:
            job = Job(source=p.source, source_id=sid, first_seen_at=now)
            session.add(job)
            stats["new"] += 1
        elif job.content_hash == h:
            job.last_seen_at, job.is_active = now, True
            stats["unchanged"] += 1
            continue
        else:
            stats["updated"] += 1
        job.title, job.company, job.location = p.title[:500], p.company, p.location
        job.remote, job.url, job.description, job.tags = p.remote, p.url, p.description, p.tags
        job.posted_at, job.content_hash, job.last_seen_at, job.is_active = p.posted_at, h, now, True
        if settings.extract_jobs_with_llm:
            try:
                jp = await extract_job(f"{p.title}\n{p.description}")
                job.required_skills = jp.required_skills + jp.nice_to_have_skills
            except Exception as e:  # noqa: BLE001
                log.warning("LLM job extraction failed, using keywords: %s", e)
                job.required_skills = extract_skills_from_text(p.description, p.tags)
        else:
            job.required_skills = extract_skills_from_text(p.description, p.tags)
        to_embed.append(job)

    if to_embed:
        vectors = await asyncio.to_thread(embed, [job_text(j) for j in to_embed])
        for job, vec in zip(to_embed, vectors):
            job.embedding = vec.tolist()


async def expire_jobs(session, stats: Counter) -> None:
    now = datetime.now(timezone.utc)
    res = await session.execute(update(Job).where(
        Job.is_active.is_(True), Job.last_seen_at < now - timedelta(days=settings.job_stale_days)
    ).values(is_active=False))
    stats["deactivated"] += res.rowcount or 0
    res = await session.execute(delete(Job).where(
        Job.is_active.is_(False), Job.last_seen_at < now - timedelta(days=settings.job_ttl_days),
        ~exists().where(Application.job_id == Job.id)))
    stats["deleted"] += res.rowcount or 0


async def refresh_jobs(*, only_if_stale: bool = False) -> dict:
    """Run one refresh, or skip if another is already running.

    Redis redelivers a task that isn't acknowledged within an hour (e.g. the machine slept), so two copies
    can overlap and insert the same jobs. The Postgres advisory lock lasts as long as its connection: it
    can't expire mid-run, and it is released if the worker dies.
    """
    engine, Session = make_worker_sessionmaker()
    try:
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")  # no long idle transaction
            if not await conn.scalar(select(func.pg_try_advisory_lock(REFRESH_LOCK_ID))):
                log.info("refresh skipped: another refresh is already running")
                return {"status": "skipped", "reason": "another refresh is already running"}
            try:
                if only_if_stale:
                    cutoff = func.now() - timedelta(hours=6)
                    recent = exists().where(Job.is_active.is_(True), Job.last_seen_at > cutoff)
                    if await conn.scalar(select(recent)):
                        return {"status": "skipped", "reason": "index is current"}
                return await _refresh(Session)
            finally:
                await conn.execute(select(func.pg_advisory_unlock(REFRESH_LOCK_ID)))
    finally:
        await engine.dispose()


async def _refresh(Session) -> dict:
    stats: Counter = Counter()
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": "HireMind/0.1 (student project)"}) as client:
        for scraper in SCRAPERS:
            try:
                postings = await scraper(client)
            except Exception as e:  # noqa: BLE001  one broken source must not stop the others
                log.exception("scraper %s failed: %s", scraper.__name__, e)
                stats[f"failed_{scraper.__name__}"] += 1
                continue
            async with Session() as s:
                await upsert_postings(s, postings, stats)
                await s.commit()
            log.info("%s: %d postings", scraper.__name__, len(postings))
        async with Session() as s:
            await expire_jobs(s, stats)
            await s.commit()
        try:
            stats.update(await refresh_forms(Session, client))
        except Exception as e:  # noqa: BLE001  the jobs themselves are already saved
            log.exception("reading application forms failed: %s", e)
    log.info("refresh done: %s", dict(stats))
    return dict(stats)
