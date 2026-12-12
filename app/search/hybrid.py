"""Stage 1 of matching: hybrid retrieval.

Dense: pgvector cosine search on job embeddings (semantic match).
Keyword: Postgres full-text search ranked with ts_rank_cd (exact terms like 'LangGraph', 'Kafka').
The two lists are merged with Reciprocal Rank Fusion (RRF).

Note: ts_rank_cd is a BM25-like keyword ranker, not literal BM25. For true BM25 inside Postgres,
swap in the ParadeDB `pg_search` extension (see README, "A note on BM25").
"""
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.embeddings import aembed_query
from app.models import Job

RRF_K = 60


@dataclass
class Candidate:
    job: Job
    dense: float = 0.0
    keyword: float = 0.0
    rrf: float = 0.0


async def hybrid_search(session: AsyncSession, query: str, k_each: int = 50, top_n: int = settings.rerank_candidates,
                        remote_only: bool = False) -> list[Candidate]:
    qvec = (await aembed_query(query)).tolist()
    await session.execute(text("SET LOCAL hnsw.ef_search = 100"))  # let HNSW return up to 100 rows

    filters = [Job.is_active.is_(True)]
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
