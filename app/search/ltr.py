"""Learning-to-rank: train LightGBM LambdaRank on what users actually click and apply to.

Each search logs an 'impression' row per shown job with its features.
Labels: apply = 2, click = 1, shown but ignored = 0. One search = one ranking group.
"""
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import select

from app.models import Interaction
from app.search.rerank import FEATURES


async def load_training_frame(sessionmaker) -> pd.DataFrame:
    async with sessionmaker() as s:
        rows = (await s.execute(select(Interaction.search_id, Interaction.job_id,
                                       Interaction.event, Interaction.features))).all()
    impressions = {(sid, jid): f for sid, jid, ev, f in rows if ev == "impression" and f and jid}
    labels: dict = defaultdict(int)
    for sid, jid, ev, _ in rows:
        if ev == "click":
            labels[(sid, jid)] = max(labels[(sid, jid)], 1)
        elif ev == "apply":
            labels[(sid, jid)] = 2

    records = [{"search_id": sid, "label": labels.get((sid, jid), 0), **{k: f.get(k, 0.0) for k in FEATURES}}
               for (sid, jid), f in impressions.items()]
    df = pd.DataFrame(records)
    if df.empty:
        return df
    # Only searches where the user engaged with at least one result carry ranking signal
    has_positive = df.groupby("search_id")["label"].transform("max") > 0
    return df[has_positive]


def train_ranker(df: pd.DataFrame, out_path: str, min_groups: int = 30) -> dict:
    import lightgbm as lgb

    groups = np.array(df["search_id"].unique(), copy=True) if not df.empty else np.array([])
    if len(groups) < min_groups:
        return {"status": "skipped", "reason": f"only {len(groups)} searches with clicks, need {min_groups}"}

    rng = np.random.default_rng(42)
    rng.shuffle(groups)
    split = int(len(groups) * 0.8)
    train = df[df.search_id.isin(groups[:split])].sort_values("search_id")
    valid = df[df.search_id.isin(groups[split:])].sort_values("search_id")

    model = lgb.LGBMRanker(objective="lambdarank", n_estimators=300, learning_rate=0.05,
                           num_leaves=15, min_child_samples=5, verbose=-1)
    model.fit(
        train[FEATURES], train["label"], group=train.groupby("search_id", sort=False).size().to_numpy(),
        eval_set=[(valid[FEATURES], valid["label"])],
        eval_group=[valid.groupby("search_id", sort=False).size().to_numpy()],
        eval_at=[5, 10], callbacks=[lgb.early_stopping(30, verbose=False)],
    )
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    model.booster_.save_model(out_path)
    return {"status": "trained", "searches": int(len(groups)),
            "valid_scores": {k: {m: float(s) for m, s in v.items()} for k, v in model.best_score_.items()}}
