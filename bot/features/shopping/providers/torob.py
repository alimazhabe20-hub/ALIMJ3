"""Torob shopping provider — resilient search."""
from __future__ import annotations

import httpx

from bot.features.shopping.shared import (
    UA,
    _SEARCH_SEM,
    _STATS,
    _circuit_is_open,
    _with_retry,
    _normalize_market_price,
    _normalize_availability,
    _is_used_listing,
    _wants_used,
    logger,
)


async def _direct_torob(query: str, max_price: int, limit: int) -> list[dict]:
    if _circuit_is_open("torob"):
        return []

    async def _do() -> list[dict]:
        async with _SEARCH_SEM:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=7.0, pool=6.0),
                follow_redirects=True,
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
                    "Referer": "https://torob.com/",
                    "Origin": "https://torob.com",
                },
            ) as client:
                # برای بودجه متوسط/پایین sort=price کمک می‌کند؛ برای بقیه relevance بهتر است
                params = {
                    "q": query,
                    "page": 0,
                    "size": min(max(16, limit * 3), 48),
                    "source": "next",
                }
                if max_price and 100_000 < max_price < 12_000_000:
                    params["sort"] = "price"
                r = await client.get(
                    "https://api.torob.com/v4/base-product/search/",
                    params=params,
                )
        if r.status_code >= 400:
            raise RuntimeError(f"torob status {r.status_code}")
        data = r.json()
        raw = data.get("results") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            # بعضی نسخه‌ها کلید دیگری دارند
            raw = data.get("products") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return []
        out: list[dict] = []
        seen: set[str] = set()
        for item in raw:
            if not isinstance(item, dict) or item.get("is_adv") is True:
                continue
            title = str(
                item.get("name1") or item.get("name") or item.get("title") or ""
            ).strip()
            price = _normalize_market_price(
                item.get("price")
                if item.get("price") not in (None, 0, "0")
                else item.get("min_price"),
                title,
            )
            key = str(item.get("random_key") or item.get("prk") or "").strip()
            link = str(item.get("page_url") or item.get("url") or "").strip() or (
                f"https://torob.com/p/{key}/" if key else ""
            )
            avail = _normalize_availability(str(item.get("availability") or ""))
            from urllib.parse import urlparse
            parsed_link = urlparse(link)
            if (
                not title
                or not price
                or parsed_link.scheme != "https"
                or parsed_link.hostname not in ("torob.com", "www.torob.com")
                or not __import__("re").search(r"^/p/[a-z0-9-]+/?$", parsed_link.path or "", __import__("re").I)
                or link in seen
                or (max_price and price > max_price)
            ):
                continue
            if _is_used_listing(title) and not _wants_used(query):
                continue
            seen.add(link)
            out.append(
                {
                    "title": title,
                    "url": link,
                    "price": price,
                    "seller": str(item.get("seller_name") or "").strip(),
                    "source": "ترب",
                    "availability": avail,
                    "_verified_direct": True,
                    "_price_evidence": "torob_live_api",
                    "_url_verified": True,
                }
            )
            if len(out) >= limit:
                break
        if out:
            _STATS["direct_ok"] += 1
            logger.info("torob hit q=%r n=%d", query[:40], len(out))
        return out

    result = await _with_retry(_do, source="torob", max_attempts=3, base_delay=0.6)
    return result if isinstance(result, list) else []
