"""Digikala shopping provider — resilient API + HTML/NEXT_DATA fallback."""
from __future__ import annotations

import json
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
    _parse_price,
    _normalize_market_price,
    _normalize_availability,
    _is_used_listing,
    _wants_used,
    _jsonld_products,
    logger,
)


def _digikala_product_url(item: dict) -> str:
    """ساخت URL معتبر محصول دیجی‌کالا از فیلدهای API (رشته یا dict)."""
    if not isinstance(item, dict):
        return ""
    pid = item.get("id") or item.get("product_id")

    def _from_value(val: Any) -> str:
        if val is None:
            return ""
        if isinstance(val, dict):
            uri = val.get("uri") or val.get("url") or val.get("path") or ""
            if isinstance(uri, str) and uri.strip():
                return uri.strip()
            return ""
        s = str(val).strip()
        if s.startswith("{") and "uri" in s:
            return ""
        return s

    for key in ("url", "url_code", "page_url", "product_url"):
        link = _from_value(item.get(key))
        if link:
            break
    else:
        link = ""

    if not link and isinstance(item.get("default_variant"), dict):
        link = _from_value(item["default_variant"].get("url"))

    if link:
        if link.startswith("http"):
            return link.split("?")[0].rstrip("/") + "/"
        if not link.startswith("/"):
            link = "/" + link
        if "/product/" not in link and pid:
            link = f"/product/dkp-{pid}/"
        return "https://www.digikala.com" + link

    if pid:
        return f"https://www.digikala.com/product/dkp-{pid}/"
    return ""


def _extract_price_from_item(item: dict) -> int | None:
    """Extract a real selling price from Digikala API/NEXT_DATA variants.

    Digikala price fields are commonly Rial, while explicitly named *_toman
    fields are Toman. Prefer selling price over list/RRP price.
    """
    if not isinstance(item, dict):
        return None
    title = str(item.get("title_fa") or item.get("title") or item.get("name") or "")
    candidates: list[tuple[Any, bool]] = []  # (value, explicitly_toman)

    def add(value: Any, toman: bool = False) -> None:
        if value not in (None, "", 0, "0"):
            candidates.append((value, toman))

    add(item.get("price_toman"), True)
    add(item.get("selling_price"))
    add(item.get("price")) if not isinstance(item.get("price"), dict) else None
    price_obj = item.get("price") if isinstance(item.get("price"), dict) else {}
    add(price_obj.get("selling_price"))
    add(price_obj.get("price"))
    variant = item.get("default_variant") if isinstance(item.get("default_variant"), dict) else {}
    variant_price = variant.get("price") if isinstance(variant.get("price"), dict) else {}
    add(variant_price.get("selling_price"))
    add(variant_price.get("price"))
    # RRP is only a last resort; it can be stale or not the checkout price.
    add(variant_price.get("rrp_price"))
    add(price_obj.get("rrp_price"))
    add(item.get("min_price"))

    for raw, explicitly_toman in candidates:
        value = _parse_price(raw)
        if not value:
            continue
        # Digikala API selling_price/rrp_price are Rial (not Toman),
        # including inexpensive products below 5M Toman. Only the
        # explicitly named price_toman field is already in Toman.
        if not explicitly_toman:
            value //= 10
        normalized = _normalize_market_price(value, title)
        if normalized:
            return normalized
    return None


def _item_to_row(item: dict, query: str, max_price: int) -> dict | None:
    """یک آیتم خام را به ردیف استاندارد تبدیل و فیلتر کن."""
    if not isinstance(item, dict):
        return None
    title = str(
        item.get("title_fa") or item.get("title") or item.get("name") or ""
    ).strip()
    if not title or len(title) < 3:
        return None
    price = _extract_price_from_item(item)
    if not price:
        return None
    if max_price and price > max_price:
        return None
    if _is_used_listing(title) and not _wants_used(query):
        return None
    link = _digikala_product_url(item)
    if not link:
        # از NEXT_DATA گاهی فقط id می‌آید
        pid = item.get("id") or item.get("product_id")
        if pid:
            link = f"https://www.digikala.com/product/dkp-{pid}/"
    if not link:
        return None
    status = str(
        item.get("status")
        or item.get("availability")
        or (
            (item.get("default_variant") or {}).get("status")
            if isinstance(item.get("default_variant"), dict)
            else ""
        )
        or ""
    )
    return {
        "title": title,
        "url": link,
        "price": price,
        "seller": "دیجی‌کالا",
        "source": "دیجی‌کالا",
        "availability": _normalize_availability(status),
        "_verified_direct": True,
    }


def _parse_next_data(html: str, query: str, max_price: int, limit: int) -> list[dict]:
    """استخراج محصولات از __NEXT_DATA__ (ساختار Next.js دیجی‌کالا)."""
    m = re.search(
        r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
        html,
        re.DOTALL | re.I,
    )
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []

    products: list[dict] = []

    def walk(obj: Any, depth: int = 0) -> None:
        if depth > 12 or len(products) >= limit * 3:
            return
        if isinstance(obj, dict):
            # شکل رایج: {"products": [...]} یا {"data": {"products": [...]}}
            for key in ("products", "product_list", "items", "results"):
                val = obj.get(key)
                if isinstance(val, list) and val and isinstance(val[0], dict):
                    # تشخیص لیست محصول با وجود title یا id
                    sample = val[0]
                    if any(k in sample for k in ("title_fa", "title", "id", "product_id", "url")):
                        products.extend(x for x in val if isinstance(x, dict))
                        return
            for v in obj.values():
                walk(v, depth + 1)
        elif isinstance(obj, list):
            for x in obj[:50]:
                walk(x, depth + 1)

    walk(data)

    out: list[dict] = []
    seen: set[str] = set()
    for item in products:
        row = _item_to_row(item, query, max_price)
        if not row:
            continue
        u = row["url"]
        if u in seen:
            continue
        seen.add(u)
        out.append(row)
        if len(out) >= limit:
            break
    return out


def _parse_html_cards(soup: BeautifulSoup, query: str, max_price: int, limit: int) -> list[dict]:
    """پارس کارت‌های محصول از HTML خام (سلکتورهای رایج دیجی‌کالا)."""
    out: list[dict] = []
    seen: set[str] = set()

    # لینک‌های محصول
    anchors = soup.select('a[href*="/product/dkp-"]')
    for a in anchors:
        href = (a.get("href") or "").strip()
        if not href or "/product/dkp-" not in href:
            continue
        if not href.startswith("http"):
            href = "https://www.digikala.com" + (href if href.startswith("/") else "/" + href)
        href = href.split("?")[0].rstrip("/") + "/"
        if href in seen:
            continue

        # عنوان
        title = ""
        for sel in ("h3", "h2", "p", "span"):
            node = a.select_one(sel)
            if node:
                t = node.get_text(" ", strip=True)
                if len(t) > 8:
                    title = t
                    break
        if not title:
            title = a.get("title") or a.get_text(" ", strip=True)
        title = re.sub(r"\s+", " ", title or "").strip()
        if len(title) < 5:
            continue

        # قیمت در نزدیکی لینک
        price = None
        parent = a
        for _ in range(4):
            parent = parent.parent if parent else None
            if parent is None:
                break
            text = parent.get_text(" ", strip=True)
            # عددهای بزرگ با تومان
            for m in re.finditer(
                r"([0-9۰-۹٠-٩]{1,3}(?:(?:[,٬،]\s*)?[0-9۰-۹٠-٩]{3}){1,4})\s*(?:تومان|تومن)?",
                text,
            ):
                p = _normalize_market_price(m.group(1), title)
                if p and 50_000 <= p <= 2_000_000_000:
                    price = p
                    break
            if price:
                break

        if not price:
            continue
        if max_price and price > max_price:
            continue
        if _is_used_listing(title) and not _wants_used(query):
            continue

        seen.add(href)
        out.append(
            {
                "title": title[:180],
                "url": href,
                "price": price,
                "seller": "دیجی‌کالا",
                "source": "دیجی‌کالا",
                "availability": "",
                "_verified_direct": True,
            }
        )
        if len(out) >= limit:
            break
    return out


async def _digikala_html_fallback(query: str, max_price: int, limit: int) -> list[dict]:
    """Fallback قوی: NEXT_DATA → کارت HTML → JSON-LD."""
    if _circuit_is_open("digikala_html"):
        return []
    url = f"https://www.digikala.com/search/?q={quote_plus(query)}"

    async def _do() -> list[dict]:
        async with _SEARCH_SEM:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(22.0, connect=8.0, pool=6.0),
                follow_redirects=True,
                headers={
                    "User-Agent": UA,
                    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Referer": "https://www.digikala.com/",
                    "Cache-Control": "no-cache",
                },
            ) as client:
                r = await client.get(url)
        if r.status_code >= 400:
            raise RuntimeError(f"digikala html {r.status_code}")
        html = r.text
        # ۱) __NEXT_DATA__ — بهترین منبع
        cleaned = _parse_next_data(html, query, max_price, limit)
        if cleaned:
            _STATS["direct_ok"] += 1
            logger.info("digikala NEXT_DATA hit q=%r n=%d", query[:40], len(cleaned))
            return cleaned
        # ۲) کارت‌های HTML
        soup = BeautifulSoup(html, "html.parser")
        cleaned = _parse_html_cards(soup, query, max_price, limit)
        if cleaned:
            _STATS["direct_ok"] += 1
            logger.info("digikala HTML cards hit q=%r n=%d", query[:40], len(cleaned))
            return cleaned
        # ۳) JSON-LD قدیمی
        out = _jsonld_products(soup, "digikala.com", limit)
        cleaned = []
        for x in out:
            title = str(x.get("title") or "")
            p = _normalize_market_price(x.get("price"), title)
            if not p:
                continue
            if max_price and p > max_price:
                continue
            if _is_used_listing(title) and not _wants_used(query):
                continue
            x["price"] = p
            x["source"] = "دیجی‌کالا"
            x["seller"] = x.get("seller") or "دیجی‌کالا"
            x["_verified_direct"] = True
            cleaned.append(x)
            if len(cleaned) >= limit:
                break
        if cleaned:
            _STATS["direct_ok"] += 1
            logger.info("digikala JSON-LD hit q=%r n=%d", query[:40], len(cleaned))
        return cleaned

    result = await _with_retry(_do, source="digikala_html", max_attempts=2)
    return result if isinstance(result, list) else []


async def _direct_digikala(query: str, max_price: int, limit: int) -> list[dict]:
    if _circuit_is_open("digikala"):
        # حتی اگر circuit باز است، HTML fallback را امتحان کن
        return await _digikala_html_fallback(query, max_price, limit)

    async def _do() -> list[dict]:
        async with _SEARCH_SEM:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(18.0, connect=7.0, pool=6.0),
                follow_redirects=True,
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
                    "Referer": "https://www.digikala.com/",
                    "Origin": "https://www.digikala.com",
                    "X-Requested-With": "XMLHttpRequest",
                },
            ) as client:
                params: dict[str, Any] = {"q": query, "page": 1}
                if any(
                    k in query.lower()
                    for k in (
                        "گوشی", "موبایل", "شیائومی", "xiaomi", "سامسونگ",
                        "آیفون", "iphone", "poco", "redmi",
                    )
                ):
                    params["has_selling_stock"] = 1
                r = await client.get(
                    "https://api.digikala.com/v1/search/",
                    params=params,
                )
        if r.status_code >= 400:
            raise RuntimeError(f"digikala status {r.status_code}")
        data = r.json()
        raw = ((data.get("data") or {}).get("products") if isinstance(data, dict) else None)
        if not isinstance(raw, list):
            return []
        out: list[dict] = []
        for item in raw:
            row = _item_to_row(item, query, max_price)
            if row:
                out.append(row)
            if len(out) >= limit:
                break
        if out:
            _STATS["direct_ok"] += 1
        return out

    result = await _with_retry(_do, source="digikala", max_attempts=3, base_delay=0.5)
    rows = result if isinstance(result, list) else []
    if not rows:
        logger.info("digikala API empty/timeout → HTML fallback q=%r", query[:60])
        rows = await _digikala_html_fallback(query, max_price, limit)
    return rows
