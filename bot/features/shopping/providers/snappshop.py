"""SnappShop shopping provider — HTML / search page parser."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from bot.features.shopping.shared import (
    UA,
    _SEARCH_SEM,
    _STATS,
    _circuit_is_open,
    _with_retry,
    _normalize_market_price,
    logger,
)


async def _direct_snappshop(query: str, max_price: int, limit: int) -> list[dict]:
    if _circuit_is_open("snappshop"):
        return []

    async def _do() -> list[dict]:
        async with _SEARCH_SEM:
            # SnappShop search URL pattern
            url = f"https://snappshop.ir/search/{quote_plus(query)}"
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(18.0, connect=7.0),
                follow_redirects=True,
                headers={
                    "User-Agent": UA,
                    "Accept": "text/html,application/xhtml+xml,application/json",
                    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
                    "Referer": "https://snappshop.ir/",
                },
            ) as client:
                r = await client.get(url)
                if r.status_code >= 400:
                    # fallback query param style
                    r = await client.get(f"https://snappshop.ir/search?q={quote_plus(query)}")
                    if r.status_code >= 400:
                        return []

                soup = BeautifulSoup(r.text, "html.parser")
                out: list[dict] = []
                seen: set[str] = set()

                # Product cards / links
                candidates = soup.select(
                    "a[href*='/product'], a[href*='/p/'], "
                    "[class*='product-card'] a, [class*='ProductCard'] a, "
                    "article a, .product-item a"
                )
                for link_el in candidates:
                    href = (link_el.get("href") or "").strip()
                    if not href:
                        continue
                    if href.startswith("/"):
                        href = "https://snappshop.ir" + href
                    if "snappshop.ir" not in href or href in seen:
                        continue
                    seen.add(href)

                    # Title from link or parent card
                    title = link_el.get_text(" ", strip=True)
                    parent = link_el.parent
                    if parent and len(title) < 8:
                        t2 = parent.get_text(" ", strip=True)
                        if len(t2) > len(title):
                            title = t2
                    title = re.sub(r"\s+", " ", title).strip()[:220]
                    if len(title) < 6:
                        continue

                    price = None
                    # look around parent for price
                    scope = parent if parent else link_el
                    price_el = scope.select_one(
                        "[class*='price'], [class*='Price'], [class*='amount']"
                    ) if hasattr(scope, "select_one") else None
                    if price_el:
                        price = _normalize_market_price(price_el.get_text(" ", strip=True), title)
                    if not price:
                        txt = scope.get_text(" ", strip=True) if hasattr(scope, "get_text") else title
                        m = re.search(r"([0-9۰-۹][0-9۰-۹,٬\.]{3,})\s*(?:تومان|تومن|ریال)", txt)
                        if m:
                            price = _normalize_market_price(m.group(1), title)

                    if max_price and price and price > max_price:
                        continue

                    avail = ""
                    low = (scope.get_text(" ", strip=True) if hasattr(scope, "get_text") else "").lower()
                    if re.search(r"ناموجود|اتمام", low):
                        avail = "ناموجود"
                    elif re.search(r"موجود", low):
                        avail = "موجود"

                    out.append({
                        "source": "اسنپ‌شاپ",
                        "title": title,
                        "url": href,
                        "price": price,
                        "availability": avail,
                        "seller": "اسنپ‌شاپ",
                        "_verified_direct": bool(price),
                    })
                    if len(out) >= max(limit, 6):
                        break

                _STATS["direct_ok"] = _STATS.get("direct_ok", 0) + (1 if out else 0)
                return out

    try:
        result = await _with_retry(lambda: _do(), source="snappshop", max_attempts=2)
        return result if isinstance(result, list) else []
    except Exception as exc:
        logger.debug("snappshop search failed: %s", exc)
        return []
