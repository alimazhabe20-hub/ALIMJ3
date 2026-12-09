"""Circuit breaker and retry helpers for shopping providers."""
from __future__ import annotations

import asyncio
import random
import time
from typing import Any, Awaitable, Callable

from bot.features.shopping.models import (
    CIRCUIT_COOLDOWN,
    CIRCUIT_FAIL_THRESHOLD,
    MAX_RETRIES,
)

try:
    from bot.logger import logger
except Exception:  # pragma: no cover
    import logging
    logger = logging.getLogger("rooze_ziba")

# source → (fail_count, open_until)
_CIRCUIT: dict[str, tuple[int, float]] = {}

_STATS = {
    "searches": 0,
    "cache_hits": 0,
    "direct_ok": 0,
    "web_ok": 0,
    "empty": 0,
    "errors": 0,
    "retries": 0,
    "circuit_open": 0,
}


def get_stats() -> dict[str, int]:
    return dict(_STATS)


def bump_stat(key: str, n: int = 1) -> None:
    _STATS[key] = _STATS.get(key, 0) + n


def _circuit_is_open(source: str) -> bool:
    state = _CIRCUIT.get(source)
    if not state:
        return False
    fails, open_until = state
    if time.time() < open_until:
        _STATS["circuit_open"] += 1
        return True
    # cooldown expired → half-open (reset)
    if fails >= CIRCUIT_FAIL_THRESHOLD:
        _CIRCUIT[source] = (0, 0.0)
    return False


def _circuit_record_success(source: str) -> None:
    _CIRCUIT[source] = (0, 0.0)


def _circuit_record_failure(source: str) -> None:
    fails, _ = _CIRCUIT.get(source, (0, 0.0))
    fails += 1
    # digikala/torob are flaky from outside Iran
    if source in ("digikala", "digikala_html", "torob"):
        threshold = max(CIRCUIT_FAIL_THRESHOLD, 10)
        cooldown = 20
    else:
        threshold = CIRCUIT_FAIL_THRESHOLD
        cooldown = CIRCUIT_COOLDOWN
    open_until = time.time() + cooldown if fails >= threshold else 0.0
    _CIRCUIT[source] = (fails, open_until)
    if open_until:
        logger.warning(
            "shopping circuit OPEN for %s (%d fails, cooldown=%ss)",
            source, fails, cooldown,
        )


async def _with_retry(
    coro_factory: Callable[[], Awaitable[Any]],
    *,
    source: str = "generic",
    max_attempts: int = MAX_RETRIES,
    base_delay: float = 0.6,
) -> Any:
    """Run coroutine with exponential backoff + jitter and circuit breaker."""
    if _circuit_is_open(source):
        return None
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = await coro_factory()
            _circuit_record_success(source)
            return result
        except Exception as exc:
            last_exc = exc
            _STATS["retries"] += 1
            _STATS["errors"] += 1
            if attempt >= max_attempts:
                _circuit_record_failure(source)
                if source in ("digikala", "digikala_html"):
                    logger.warning(
                        "shopping %s failed after %d attempts: %s: %s",
                        source, attempt, type(exc).__name__, str(exc)[:500],
                    )
                else:
                    logger.debug("shopping %s failed after %d attempts: %s", source, attempt, exc)
                break
            delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.35)
            await asyncio.sleep(delay)
    return None


def open_circuits() -> list[str]:
    return [k for k, (f, until) in _CIRCUIT.items() if time.time() < until]
