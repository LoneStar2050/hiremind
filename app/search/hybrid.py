"""Stage 1 of matching: hybrid retrieval.

Dense: pgvector cosine search on job embeddings (semantic match).
Keyword: Postgres full-text search ranked with ts_rank_cd (exact terms like 'LangGraph', 'Kafka').
The two lists are merged with Reciprocal Rank Fusion (RRF).

Note: ts_rank_cd is a BM25-like keyword ranker, not literal BM25. For true BM25 inside Postgres,
swap in the ParadeDB `pg_search` extension (see README, "A note on BM25").
"""
import asyncio
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.embeddings import aembed_query
from app.models import Job
from app.search.intent import ENTRY_TITLE, Intent, build_filters, is_entry_level, parse_query
from app.visa import MENTIONS, visa_sponsorship

RRF_K = 60
PLACES_TTL = 600  # seconds
_places: tuple[float, dict[str, int]] | None = None
_sponsoring: tuple[float, list[int]] | None = None


@dataclass
class Candidate:
    job: Job
    dense: float = 0.0
    keyword: float = 0.0
    rrf: float = 0.0


async def hybrid_search(session: AsyncSession, query: str, k_each: int = 50, top_n: int = settings.rerank_candidates,
                        remote_only: bool = False, extra_filters=()) -> list[Candidate]:
    qvec = (await aembed_query(query)).tolist()
    await session.execute(text("SET LOCAL hnsw.ef_search = 100"))  # let HNSW return up to 100 rows
    # HNSW applies filters after picking the nearest rows; keep scanning until enough of them pass
    await session.execute(text("SET LOCAL hnsw.iterative_scan = 'strict_order'"))

    filters = [Job.is_active.is_(True), *extra_filters]
    if remote_only:
        filters.append(Job.remote.is_(True))

    dist = Job.embedding.cosine_distance(qvec)
    dense_rows = (await session.execute(
        select(Job.id, (1 - dist).label("score"))
        .where(*filters, Job.embedding.is_not(None)).order_by(dist).limit(k_each)
    )).all()

    tsq = func.websearch_to_tsquery("english", query)
    kw_rows = (await session.execute(
        select(Job.id, func.ts_rank_cd(Job.tsv, tsq).label("score"))
        .where(*filters, Job.tsv.op("@@")(tsq)).order_by(desc("score")).limit(k_each)
    )).all()

    fused: dict[int, float] = defaultdict(float)
    dense_s, kw_s = {}, {}
    for rank, (jid, score) in enumerate(dense_rows):
        fused[jid] += 1.0 / (RRF_K + rank + 1)
        dense_s[jid] = float(score)
    for rank, (jid, score) in enumerate(kw_rows):
        fused[jid] += 1.0 / (RRF_K + rank + 1)
        kw_s[jid] = float(score)

    ids = sorted(fused, key=fused.get, reverse=True)[:top_n]
    if not ids:
        return []
    jobs = {j.id: j for j in (await session.scalars(select(Job).where(Job.id.in_(ids)))).all()}
    return [Candidate(job=jobs[i], dense=dense_s.get(i, 0.0), keyword=kw_s.get(i, 0.0), rrf=fused[i])
            for i in ids if i in jobs]


async def known_places(session: AsyncSession) -> dict[str, int]:
    """Every part of every active job's location ("Utrecht, Nederland" -> utrecht, nederland), with job counts."""
    global _places
    if _places is None or time.monotonic() - _places[0] > PLACES_TTL:
        rows = await session.scalars(select(Job.location).where(Job.is_active, Job.location.is_not(None)))
        parts = Counter(p.strip().lower() for loc in rows for p in re.split(r"[,;/|()]", loc))
        _places = (time.monotonic(), {p: n for p, n in parts.items() if len(p) > 2 and not p.isdigit()})
    return _places[1]


async def sponsoring_jobs(session: AsyncSession) -> list[int]:
    """IDs of active jobs whose post offers visa sponsorship, at least in some cases."""
    global _sponsoring
    if _sponsoring is None or time.monotonic() - _sponsoring[0] > PLACES_TTL:
        rows = (await session.execute(
            select(Job.id, Job.description).where(Job.is_active, Job.description.op("~*")(MENTIONS)))).all()
        offers = await asyncio.to_thread(lambda: [i for i, text_ in rows if visa_sponsorship(text_) in ("yes", "some")])
        _sponsoring = (time.monotonic(), offers)
    return _sponsoring[1]


@dataclass
class SearchOutcome:
    candidates: list[Candidate]
    intent: Intent
    dropped: list[str]  # requirements no job could meet, so they were ignored


async def with_preferred(session: AsyncSession, found: list[Candidate], query: str, remote_only: bool, filters,
                         prefer) -> list[Candidate]:
    extra = await hybrid_search(session, query, top_n=5, remote_only=remote_only, extra_filters=[*filters, prefer])
    have = {c.job.id for c in found}
    return found + [c for c in extra if c.job.id not in have]


async def find_jobs(session: AsyncSession, query: str, top_n: int = settings.rerank_candidates,
                    remote_only: bool = False, place: str = "", visa: bool = False,
                    always=(), prefer=None) -> SearchOutcome:
    """Hybrid search that respects level, place, remote and skills mentioned in the query.
    If nothing matches, requirements are dropped one at a time, least important first, and reported.
    place: a cleaned place name that also appears in the query. visa: only jobs that offer sponsorship, even if
    the query doesn't say so. always: filters that are never dropped.
    prefer: a filter for jobs worth adding a few of, even if others match better. They must meet everything else."""
    places = await known_places(session)
    if place:  # certainly a place, even if no job is there
        places = {**places, place: len(places) + 1}
    intent = parse_query(query, places)
    intent.visa = intent.visa or visa
    filters = build_filters(intent, await sponsoring_jobs(session) if intent.visa else None)
    dropped: list[str] = []
    while True:
        found = await hybrid_search(session, intent.text, top_n=top_n, remote_only=remote_only,
                                    extra_filters=[*always, *filters.values()])
        if intent.level == "junior" and "junior level" in filters:
            # Few titles say "junior" or "graduate", so fetch those separately or they can miss the cut
            entry = await hybrid_search(session, intent.text, top_n=top_n, remote_only=remote_only, extra_filters=[
                *always, *filters.values(), Job.title.op("~*")(ENTRY_TITLE.pattern.replace(r"\b", r"\y"))])
            entry = [c for c in entry if is_entry_level(c.job.title)]
            first = {c.job.id for c in entry}
            found = entry + [c for c in found if c.job.id not in first]
        if found and prefer is not None:
            found = await with_preferred(session, found, intent.text, remote_only, [*always, *filters.values()], prefer)
        if found or not filters:
            return SearchOutcome(found, intent, dropped)
        name, _ = filters.popitem()  # build_filters puts the least important last
        dropped.append(name)
