"""Two-layer cache (memory + optional Redis) for shopping results."""
from __future__ import annotations

import json
import time
from typing import Any

from bot.features.shopping.models import CACHE_TTL
from bot.features.shopping.circuit import bump_stat

try:
    from bot.logger import logger
except Exception:  # pragma: no cover
    import logging
    logger = logging.getLogger("rooze_ziba")

_REDIS = None
_REDIS_TRIED = False
_CACHE: dict[str, tuple[float, list[dict]]] = {}

try:
    import redis.asyncio as aioredis  # type: ignore
except Exception:
    aioredis = None  # type: ignore


async def _ensure_redis() -> Any:
    """Lazy connect to Redis. Safe to call many times."""
    global _REDIS, _REDIS_TRIED
    if _REDIS is not None:
        return _REDIS
    if _REDIS_TRIED or aioredis is None:
        return None
    _REDIS_TRIED = True
    try:
        client = aioredis.from_url(
            "redis://localhost:6379/0",
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=1.5,
        )
        await client.ping()
        _REDIS = client
        logger.info("shopping: Redis connected")
        return _REDIS
    except Exception as exc:
        logger.debug("shopping: Redis unavailable: %s", exc)
        _REDIS = None
        return None


async def _cache_get(key: str) -> list[dict] | None:
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < CACHE_TTL:
        bump_stat("cache_hits")
        return [dict(x) for x in cached[1]]
    redis = await _ensure_redis()
    if redis is not None:
        try:
            raw = await redis.get(f"shop:{key}")
            if raw:
                data = json.loads(raw)
                _CACHE[key] = (time.time(), data)
                bump_stat("cache_hits")
                return [dict(x) for x in data]
        except Exception as exc:
            logger.debug("shopping cache get failed: %s", exc)
    return None


async def _cache_set(key: str, rows: list[dict]) -> None:
    payload = [dict(x) for x in rows]
    _CACHE[key] = (time.time(), payload)
    redis = await _ensure_redis()
    if redis is not None:
        try:
            await redis.setex(f"shop:{key}", CACHE_TTL, json.dumps(payload, ensure_ascii=False))
        except Exception as exc:
            logger.debug("shopping cache set failed: %s", exc)


def cache_size() -> int:
    return len(_CACHE)


def redis_connected() -> bool:
    return _REDIS is not None
