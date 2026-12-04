"""Sentence-Transformers embeddings (runs locally on CPU, free)."""
import asyncio
from functools import lru_cache

import numpy as np

from app.config import settings

# BGE models work better when short search queries get this prefix.
_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(settings.embedding_model)


def embed(texts: list[str]) -> np.ndarray:
    return _model().encode(texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False)


def embed_query(query: str) -> np.ndarray:
    prefix = _QUERY_PREFIX if "bge" in settings.embedding_model.lower() else ""
    return embed([prefix + query])[0]


# Async wrappers so the model doesn't block FastAPI's event loop.
async def aembed(texts: list[str]) -> np.ndarray:
    return await asyncio.to_thread(embed, texts)


async def aembed_query(query: str) -> np.ndarray:
    return await asyncio.to_thread(embed_query, query)
