"""Small Redis cache helpers. Cache errors never break a request."""
import json
import logging

import redis.asyncio as redis

from app.config import settings

log = logging.getLogger(__name__)
redis_client = redis.from_url(settings.redis_url, decode_responses=True)


async def cache_get(key: str):
    try:
        raw = await redis_client.get(key)
        return json.loads(raw) if raw else None
    except Exception as e:  # noqa: BLE001
        log.warning("cache get failed: %s", e)
        return None


async def cache_set(key: str, value, ttl: int = 600):
    try:
        await redis_client.set(key, json.dumps(value, default=str), ex=ttl)
    except Exception as e:  # noqa: BLE001
        log.warning("cache set failed: %s", e)


async def invalidate_user(user_id) -> None:
    try:
        async for key in redis_client.scan_iter(f"search:*{user_id}:*"):
            await redis_client.delete(key)
    except Exception as e:  # noqa: BLE001
        log.warning("cache invalidate failed: %s", e)
