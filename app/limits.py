"""Request limits, counted in Redis per person (or per address before sign-in)."""
import logging
import re
import time

from app.cache import redis_client

log = logging.getLogger(__name__)
_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}


class TooManyRequests(Exception):
    pass


def parse_rate(rate: str) -> tuple[int, int]:
    """"30/minute" -> (30, 60); "10/15 minutes" -> (10, 900)"""
    m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)?\s*(second|minute|hour|day)s?\s*", rate)
    if not m:
        raise ValueError(f'bad rate {rate!r}: write it like "30/minute"')
    return int(m[1]), int(m[2] or 1) * _SECONDS[m[3]]


async def hit(name: str, who: str, rate: str) -> None:
    """Count one request; raise if this person is over the limit."""
    most, seconds = parse_rate(rate)
    key = f"rate:{name}:{who}:{int(time.time()) // seconds}"
    try:
        async with redis_client.pipeline() as p:
            count, _ = await p.incr(key).expire(key, seconds).execute()
    except Exception as e:  # noqa: BLE001  the AI budget, which costs money, doesn't depend on Redis
        log.warning("could not check the request limit: %s", e)
        return
    if count > most:
        raise TooManyRequests
