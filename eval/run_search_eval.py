"""Search evaluation: Recall@K, MRR, nDCG for (a) hybrid retrieval only and (b) hybrid + re-ranking.

Step 1 - label:   python -m eval.run_search_eval label "python backend intern"
          prints the top 30 jobs; you decide which are relevant and add a line to eval/search_queries.jsonl:
          {"query": "python backend intern", "user_id": null, "grades": {"123": 2, "456": 1}}
Step 2 - run:     python -m eval.run_search_eval run
Re-run after every change to prompts, chunk sizes, the re-ranker or the ranker model, and compare.
"""
import asyncio
import json
import sys
import uuid
from pathlib import Path

from app.db import SessionLocal, engine
from app.search.hybrid import find_jobs
from app.search.rerank import rerank
from app.services import get_profile
from eval.metrics import mrr, ndcg_at_k, recall_at_k

QUERIES = Path(__file__).parent / "search_queries.jsonl"


async def label(query: str):
    async with SessionLocal() as s:
        for c in (await find_jobs(s, query, top_n=30)).candidates:
            print(f"{c.job.id:>6}  {c.job.title[:60]:<60}  {c.job.company or ''}")
    await engine.dispose()


async def run(k: int = 10):
    rows = [json.loads(line) for line in QUERIES.read_text().splitlines() if line.strip()]
    totals = {"hybrid": {"recall": 0, "mrr": 0, "ndcg": 0}, "reranked": {"recall": 0, "mrr": 0, "ndcg": 0}}
    async with SessionLocal() as s:
        for row in rows:
            grades = {int(j): g for j, g in row["grades"].items()}
            relevant = {j for j, g in grades.items() if g > 0}
            profile = await get_profile(s, uuid.UUID(row["user_id"])) if row.get("user_id") else None
            found = await find_jobs(s, row["query"])
            cands = found.candidates
            systems = {
                "hybrid": [c.job.id for c in cands],
                "reranked": [c.job.id for c, _, _ in await asyncio.to_thread(rerank, found.intent.text, cands, profile)],
            }
            for name, ranked in systems.items():
                totals[name]["recall"] += recall_at_k(ranked, relevant, k)
                totals[name]["mrr"] += mrr(ranked, relevant)
                totals[name]["ndcg"] += ndcg_at_k(ranked, grades, k)
    await engine.dispose()
    n = max(len(rows), 1)
    print(f"{len(rows)} queries, k={k}")
    print(f"{'system':<10} {'Recall@'+str(k):>10} {'MRR':>8} {'nDCG@'+str(k):>9}")
    for name, t in totals.items():
        print(f"{name:<10} {t['recall']/n:>10.3f} {t['mrr']/n:>8.3f} {t['ndcg']/n:>9.3f}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "label":
        asyncio.run(label(" ".join(sys.argv[2:])))
    else:
        asyncio.run(run())
