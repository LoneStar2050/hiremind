"""Stage 2 of matching: personalised re-ranking.

1. A cross-encoder scores (query, job) pairs together - much more accurate than embeddings alone.
2. We build features per job (cross-encoder score, dense/keyword scores, skill overlap, freshness, ...).
3. If a trained LightGBM LambdaRank model exists (models/ranker.txt) it scores the features.
   Until you have enough click data, a hand-weighted formula is used instead.
"""
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import settings
from app.search.hybrid import Candidate
from app.skills import normalize_all

FEATURES = ["dense", "keyword", "rrf", "ce", "skill_overlap", "missing_skills", "days_old", "remote_match"]


@lru_cache
def _cross_encoder():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(settings.cross_encoder_model, max_length=settings.cross_encoder_max_length)


def warm_up() -> None:
    """Load the cross-encoder and run it once, so the first search doesn't have to wait for it."""
    _cross_encoder().predict([("warm up", "warm up")], show_progress_bar=False)


_ranker = None
_ranker_mtime = None


def _get_ranker():
    """Load the LightGBM model, reloading automatically when the nightly job retrains it."""
    global _ranker, _ranker_mtime
    path = Path(settings.ranker_path)
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    if mtime != _ranker_mtime:
        import lightgbm as lgb
        _ranker, _ranker_mtime = lgb.Booster(model_file=str(path)), mtime
    return _ranker


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def _job_doc(job) -> str:
    return f"{job.title} at {job.company or ''}. {(job.description or '')[:1500]}"


def build_features(candidate: Candidate, ce_score: float, profile) -> dict:
    job = candidate.job
    user_skills = set(normalize_all(profile.skills)) if profile else set()
    job_skills = set(normalize_all(job.required_skills or job.tags or []))
    overlap = len(user_skills & job_skills) / len(job_skills) if job_skills else 0.0
    seen = job.posted_at or job.first_seen_at or datetime.now(timezone.utc)
    prefs = (profile.preferences or {}) if profile else {}
    wants_remote = str(prefs.get("remote", "")).lower() in {"true", "yes", "1"}
    return {
        "dense": candidate.dense,
        "keyword": candidate.keyword,
        "rrf": candidate.rrf,
        "ce": float(ce_score),
        "skill_overlap": overlap,
        "missing_skills": float(len(job_skills - user_skills)),
        "days_old": float(max((datetime.now(timezone.utc) - seen).days, 0)),
        "remote_match": 1.0 if (wants_remote and job.remote) else 0.0,
    }


def heuristic_score(f: dict) -> float:
    return (0.35 * _sigmoid(f["ce"]) + 0.25 * f["dense"] + 0.25 * f["skill_overlap"]
            + 0.10 * min(f["keyword"] * 10, 1.0) + 0.05 * f["remote_match"]
            - 0.05 * min(f["days_old"], 30) / 30)


def rerank(query: str, candidates: list[Candidate], profile) -> list[tuple[Candidate, float, dict]]:
    """Runs synchronously (CPU-bound); call via asyncio.to_thread from async code."""
    if not candidates:
        return []
    ce_scores = _cross_encoder().predict([(query, _job_doc(c.job)) for c in candidates])
    feats = [build_features(c, s, profile) for c, s in zip(candidates, ce_scores)]

    ranker = _get_ranker()
    if ranker is not None:
        scores = ranker.predict(np.array([[f[k] for k in FEATURES] for f in feats]))
    else:
        scores = [heuristic_score(f) for f in feats]

    ranked = sorted(zip(candidates, scores, feats), key=lambda t: t[1], reverse=True)
    return [(c, float(s), f) for c, s, f in ranked]
