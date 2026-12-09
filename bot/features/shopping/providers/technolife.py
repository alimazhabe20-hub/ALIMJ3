"""Technolife shopping provider — HTML search + product cards."""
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
    _normalize_availability,
    logger,
)


async def _direct_technolife(query: str, max_price: int, limit: int) -> list[dict]:
    if _circuit_is_open("technolife"):
        return []

    async def _do() -> list[dict]:
        async with _SEARCH_SEM:
            url = f"https://www.technolife.ir/search?search={quote_plus(query)}"
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(18.0, connect=7.0),
                follow_redirects=True,
                headers={
                    "User-Agent": UA,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
                    "Referer": "https://www.technolife.ir/",
                },
            ) as client:
                r = await client.get(url)
                if r.status_code >= 400:
                    return []
                soup = BeautifulSoup(r.text, "html.parser")
                out: list[dict] = []

                # Common product card patterns on technolife
                cards = soup.select(
                    "[class*='product'], [class*='Product'], "
                    "article, .product-box, .product-item, "
                    "a[href*='/product/']"
                )
                seen: set[str] = set()
                for card in cards:
                    # Prefer link with product path
                    link_el = card if card.name == "a" else card.select_one("a[href*='/product/'], a[href*='/pr-']")
                    if not link_el:
                        continue
                    href = (link_el.get("href") or "").strip()
                    if not href or href in seen:
                        continue
                    if href.startswith("/"):
                        href = "https://www.technolife.ir" + href
                    if "technolife.ir" not in href:
                        continue
                    seen.add(href)

                    title_el = card.select_one("h2, h3, h4, .title, [class*='title'], [class*='name']")
                    title = (title_el.get_text(" ", strip=True) if title_el else "") or link_el.get_text(" ", strip=True)
                    title = re.sub(r"\s+", " ", title).strip()
                    if len(title) < 6:
                        continue

                    price = None
                    price_el = card.select_one(
                        "[class*='price'], [class*='Price'], "
                        "span[class*='amount'], .product-price"
                    )
                    if price_el:
                        price = _normalize_market_price(price_el.get_text(" ", strip=True), title)
                    if not price:
                        # try any number near تومان
                        txt = card.get_text(" ", strip=True)
                        m = re.search(r"([0-9۰-۹][0-9۰-۹,٬\.]{3,})\s*(?:تومان|تومن)", txt)
                        if m:
                            price = _normalize_market_price(m.group(1), title)

                    if max_price and price and price > max_price:
                        continue

                    avail = ""
                    low = card.get_text(" ", strip=True).lower()
                    if re.search(r"ناموجود|اتمام\s*موجودی", low):
                        avail = "ناموجود"
                    elif re.search(r"موجود|آماده\s*ارسال", low):
                        avail = "موجود"

                    out.append({
                        "source": "تکنولایف",
                        "title": title[:220],
                        "url": href,
                        "price": price,
                        "availability": avail,
                        "seller": "تکنولایف",
                        "_verified_direct": bool(price),
                    })
                    if len(out) >= max(limit, 6):
                        break

                _STATS["direct_ok"] = _STATS.get("direct_ok", 0) + (1 if out else 0)
                return out

    try:
        result = await _with_retry(lambda: _do(), source="technolife", max_attempts=2)
        return result if isinstance(result, list) else []
    except Exception as exc:
        logger.debug("technolife search failed: %s", exc)
        return []
