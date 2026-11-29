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

    for key in ("url", "url_code", "page_url", "product_url", "web_url"):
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
    """Extract a selling price from Digikala API/NEXT_DATA payloads.

    Digikala's API price values are Rial in the common response shape; fields
    explicitly suffixed with ``toman`` are already Toman.  Do not use a stale
    RRP unless no live selling price is available.
    """
    if not isinstance(item, dict):
        return None
    title = str(item.get("title_fa") or item.get("title") or item.get("name") or "")
    candidates: list[tuple[Any, bool]] = []

    def add(value: Any, toman: bool = False) -> None:
        if value not in (None, "", 0, "0"):
            candidates.append((value, toman))

    # Explicit Toman fields take priority over ambiguous numeric fields.
    for key in (
        "price_toman", "selling_price_toman", "selling_price_tooman",
        "min_price_toman", "rrp_price_tooman",
    ):
        add(item.get(key), True)

    for key in ("selling_price_rial", "price_rial", "min_price_rial"):
        add(item.get(key), False)

    add(item.get("selling_price"))
    price_obj = item.get("price") if isinstance(item.get("price"), dict) else {}
    add(price_obj.get("selling_price"))
    add(price_obj.get("price"))

    variant = item.get("default_variant") if isinstance(item.get("default_variant"), dict) else {}
    variant_price = variant.get("price") if isinstance(variant.get("price"), dict) else {}
    add(variant_price.get("selling_price"))
    add(variant_price.get("price"))

    # Some API/NEXT_DATA versions put the price under a nested product object.
    for nested_key in ("product", "variant", "default_variant"):
        nested = item.get(nested_key)
        if isinstance(nested, dict) and nested is not variant:
            add(nested.get("price_toman"), True)
            add(nested.get("selling_price_toman"), True)
            add(nested.get("selling_price"))
            nested_price = nested.get("price")
            if isinstance(nested_price, dict):
                add(nested_price.get("selling_price"))
                add(nested_price.get("price"))
            elif nested_price is not None:
                add(nested_price)

    # RRP/list prices are last-resort values only.
    add(variant_price.get("rrp_price"))
    add(price_obj.get("rrp_price"))
    add(item.get("min_price"))
    add(item.get("price") if not isinstance(item.get("price"), dict) else None)

    for raw, explicitly_toman in candidates:
        value = _parse_price(raw)
        if not value:
            continue
        if not explicitly_toman:
            value //= 10  # API money values are Rial; normalize to Toman.
        normalized = _normalize_market_price(value, title)
        if normalized:
            return normalized
    return None


def _looks_like_product(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    has_title = any(isinstance(item.get(k), str) and len(item[k].strip()) >= 3
                    for k in ("title_fa", "title", "name", "name_fa"))
    has_identity = any(item.get(k) not in (None, "") for k in
                       ("id", "product_id", "url", "url_code", "page_url", "product_url"))
    return has_title and has_identity


def _collect_product_candidates(data: Any, limit: int = 120) -> list[dict]:
    """Walk API/embedded JSON recursively; tolerate changed wrapper keys."""
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()
    stack: list[tuple[Any, int]] = [(data, 0)]
    while stack and len(found) < limit:
        obj, depth = stack.pop()
        if depth > 18:
            continue
        if isinstance(obj, dict):
            if _looks_like_product(obj):
                identity = (str(obj.get("id") or obj.get("product_id") or ""),
                            str(obj.get("url") or obj.get("url_code") or ""))
                if identity not in seen:
                    seen.add(identity)
                    found.append(obj)
            # Reverse to preserve the source's natural order with a LIFO stack.
            stack.extend((v, depth + 1) for v in reversed(list(obj.values()))
                         if isinstance(v, (dict, list)))
        elif isinstance(obj, list):
            stack.extend((v, depth + 1) for v in reversed(obj[:200])
                         if isinstance(v, (dict, list)))
    return found


def _rows_from_payload(data: Any, query: str, max_price: int, limit: int) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for item in _collect_product_candidates(data, max(120, limit * 12)):
        row = _item_to_row(item, query, max_price)
        if not row or row["url"] in seen:
            continue
        seen.add(row["url"])
        rows.append(row)
        if len(rows) >= limit:
            break
    return rows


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
    """Read Next.js and other embedded JSON payloads used by Digikala pages."""
    soup = BeautifulSoup(html, "html.parser")
    payloads: list[Any] = []
    for script in soup.find_all("script"):
        raw = script.string or script.get_text()
        if not raw or len(raw) > 12_000_000:
            continue
        script_id = str(script.get("id") or "").lower()
        script_type = str(script.get("type") or "").lower()
        # __NEXT_DATA__ is JSON; newer page builds may expose JSON in other
        # application/json scripts or in scripts containing product payloads.
        if script_id == "__next_data__" or "json" in script_type or "product" in raw[:5000].lower():
            candidate = raw.strip()
            if candidate.startswith("<!--"):
                continue
            try:
                payloads.append(json.loads(candidate))
            except Exception:
                # Some pages wrap JSON in an assignment; extract the outer object.
                first, last = candidate.find("{"), candidate.rfind("}")
                if first >= 0 and last > first:
                    try:
                        payloads.append(json.loads(candidate[first:last + 1]))
                    except Exception:
                        pass
    rows: list[dict] = []
    seen: set[str] = set()
    for payload in payloads:
        for row in _rows_from_payload(payload, query, max_price, limit):
            if row["url"] not in seen:
                seen.add(row["url"])
                rows.append(row)
                if len(rows) >= limit:
                    return rows
    return rows


def _parse_html_cards(soup: BeautifulSoup, query: str, max_price: int, limit: int) -> list[dict]:
    """Extract product cards from both legacy and current Digikala markup."""
    out: list[dict] = []
    seen: set[str] = set()
    anchors = soup.select('a[href*="/product/dkp-"]')
    price_selectors = (
        '[data-testid*="price"]', '[data-testid*="Price"]',
        '[class*="price"]', '[class*="Price"]',
    )
    number_re = re.compile(r"(?<![\w])([0-9۰-۹٠-٩]{1,3}(?:(?:[,٬،]\s*)[0-9۰-۹٠-٩]{3}){1,4}|[0-9۰-۹٠-٩]{5,12})(?![\w])")

    for a in anchors:
        href = (a.get("href") or "").strip()
        if not href or "/product/dkp-" not in href:
            continue
        if not href.startswith("http"):
            href = "https://www.digikala.com" + (href if href.startswith("/") else "/" + href)
        href = href.split("?")[0].rstrip("/") + "/"
        if href in seen:
            continue

        title = ""
        for node in [a, *a.select("h3, h2, [title]")]:
            candidate = node.get("title") or node.get_text(" ", strip=True)
            candidate = re.sub(r"\s+", " ", candidate or "").strip()
            if len(candidate) > 8:
                title = candidate
                break
        if not title:
            continue
        title = title[:180]

        price = None
        # Prefer explicit price elements/data attributes, avoiding unrelated
        # numbers such as model names, ratings, or discount percentages.
        for node in a.select(",".join(price_selectors)):
            for attr in ("data-price", "data-testid", "content", "aria-label"):
                value = node.get(attr)
                if value and attr != "data-testid":
                    parsed = _normalize_market_price(value, title)
                    if parsed:
                        price = parsed
                        break
            if price:
                break
            node_text = node.get_text(" ", strip=True)
            for match in number_re.finditer(node_text):
                parsed = _normalize_market_price(match.group(1), title)
                if parsed:
                    price = parsed
                    break
            if price:
                break

        # Digikala sometimes places the price beside (not inside) the anchor.
        parent = a
        for _ in range(6):
            parent = parent.parent if parent else None
            if parent is None:
                break
            if price is None:
                text = parent.get_text(" ", strip=True)
                for match in number_re.finditer(text):
                    value = match.group(1)
                    # If unit is explicitly Rial, convert it; otherwise the
                    # rendered storefront amount is treated as Toman.
                    left, right = text[max(0, match.start()-16):match.start()], text[match.end():match.end()+12]
                    parsed = _parse_price(value)
                    if parsed and ("ریال" in left[-10:] or "ریال" in right[:8]):
                        parsed //= 10
                    parsed = _normalize_market_price(parsed, title) if parsed else None
                    if parsed:
                        price = parsed
                        break
            if price:
                break

        if not price or (max_price and price > max_price):
            continue
        if _is_used_listing(title) and not _wants_used(query):
            continue
        seen.add(href)
        out.append({
            "title": title, "url": href, "price": price,
            "seller": "دیجی‌کالا", "source": "دیجی‌کالا",
            "availability": "", "_verified_direct": True,
        })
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
                timeout=httpx.Timeout(14.0, connect=5.0, pool=4.0),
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
            raise RuntimeError(f"digikala html status={r.status_code}")
        html = r.text
        logger.info(
            "digikala HTML fetched status=%s bytes=%d type=%s url=%s",
            r.status_code, len(r.content), r.headers.get("content-type", ""),
            str(r.url)[:180],
        )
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

        # Distinguish anti-bot pages, changed markup and unrecognized payloads.
        title_tag = soup.title.get_text(" ", strip=True) if soup.title else ""
        product_links = len(soup.select('a[href*="/product/dkp-"]'))
        json_nodes = [
            node for node in soup.find_all("script")
            if "json" in str(node.get("type") or "").lower()
            or str(node.get("id") or "").lower() == "__next_data__"
        ]
        json_scripts = len(json_nodes)
        script_summaries = []
        for node in json_nodes[:4]:
            raw_script = node.string or node.get_text() or ""
            summary = {
                "id": str(node.get("id") or "")[:60],
                "type": str(node.get("type") or "")[:60],
                "bytes": len(raw_script),
            }
            try:
                parsed = json.loads(raw_script)
                summary["root_keys"] = list(parsed.keys())[:16] if isinstance(parsed, dict) else type(parsed).__name__
                candidates = _collect_product_candidates(parsed, 5)
                summary["product_candidates"] = len(candidates)
                if candidates:
                    summary["sample_keys"] = list(candidates[0].keys())[:20]
            except Exception:
                summary["preview"] = re.sub(r"\s+", " ", raw_script[:180])
            script_summaries.append(summary)
        body_text = soup.get_text(" ", strip=True).lower()[:12000]
        blocked_markers = [
            marker for marker in ("captcha", "cloudflare", "access denied",
                                  "robot", "unusual traffic", "در حال بررسی")
            if marker in body_text
        ]
        logger.warning(
            "digikala HTML no products q=%r title=%r bytes=%d product_links=%d "
            "json_scripts=%d script_details=%s blocked=%s body_preview=%r",
            query[:40], title_tag[:100], len(r.content), product_links,
            json_scripts, script_summaries, blocked_markers or "-",
            re.sub(r"\s+", " ", soup.get_text(" ", strip=True)[:240]),
        )
        return cleaned

    result = await _with_retry(_do, source="digikala_html", max_attempts=2)
    return result if isinstance(result, list) else []


async def _direct_digikala(query: str, max_price: int, limit: int) -> list[dict]:
    """Search Digikala through autocomplete -> category Search API v2.

    Text-Lenz is a separate semantic endpoint and explicitly returns no
    products for queries marked as ineligible.  It must not be used as the
    only/general product-search route.
    """
    if _circuit_is_open("digikala"):
        return await _digikala_html_fallback(query, max_price, limit)

    async def _do() -> list[dict]:
        autocomplete_url = "https://api.digikala.com/v1/autocomplete/"
        text_lenz_url = "https://api.digikala.com/v1/search/text-lenz/"
        headers = {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
            "Referer": "https://www.digikala.com/",
            "Origin": "https://www.digikala.com",
            "X-Requested-With": "XMLHttpRequest",
        }
        found_rows: list[dict] = []
        seen_urls: set[str] = set()
        last_error = "autocomplete did not return categories"

        async with _SEARCH_SEM:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(12.0, connect=5.0, pool=4.0),
                follow_redirects=True,
                headers=headers,
            ) as client:
                # Step 1: discover relevant category IDs and optimized keywords.
                try:
                    response = await client.get(autocomplete_url, params={"q": query})
                    logger.info(
                        "digikala autocomplete response status=%s bytes=%d type=%s",
                        response.status_code, len(response.content),
                        response.headers.get("content-type", ""),
                    )
                    response.raise_for_status()
                    autocomplete = response.json()
                except (httpx.HTTPError, ValueError) as exc:
                    autocomplete = {}
                    last_error = f"autocomplete {type(exc).__name__}: {str(exc)[:140]}"
                    logger.warning("digikala autocomplete failed q=%r error=%s", query[:50], last_error)

                data = autocomplete.get("data", {}) if isinstance(autocomplete, dict) else {}
                if not isinstance(data, dict):
                    data = {}

                optimized_keywords: list[str] = []
                auto_items = data.get("auto_complete", [])
                if isinstance(auto_items, list):
                    for item in auto_items:
                        if not isinstance(item, dict):
                            continue
                        keyword = str(item.get("keyword") or "").strip()
                        if keyword and keyword not in optimized_keywords:
                            optimized_keywords.append(keyword)

                category_pairs: list[tuple[str, str]] = []
                seen_pairs: set[tuple[str, str]] = set()
                categories = data.get("categories", [])
                if isinstance(categories, list):
                    for entry in categories:
                        if not isinstance(entry, dict):
                            continue
                        category = entry.get("category")
                        if not isinstance(category, dict):
                            continue
                        category_id = category.get("id")
                        if category_id in (None, ""):
                            continue
                        keyword = str(entry.get("keyword") or "").strip() or query
                        pair = (str(category_id), keyword)
                        if pair not in seen_pairs:
                            seen_pairs.add(pair)
                            category_pairs.append(pair)

                # The autocomplete response may contain categories but no
                # keyword attached to a category. Try its suggested terms too.
                if category_pairs and optimized_keywords:
                    expanded: list[tuple[str, str]] = []
                    for category_id, category_keyword in category_pairs[:4]:
                        for keyword in (category_keyword, *optimized_keywords[:2], query):
                            keyword = str(keyword or "").strip()
                            pair = (category_id, keyword)
                            if keyword and pair not in {x for x in expanded}:
                                expanded.append(pair)
                    category_pairs = expanded

                # Step 2: category-specific Search API v2.
                # The public endpoint requires the category ID in the path;
                # /v1/search/ and /v3/search/ are not valid general routes.
                for category_id, keyword in category_pairs[:8]:
                    endpoint = f"https://api.digikala.com/v2/category/{category_id}/"
                    try:
                        result = await client.get(
                            endpoint,
                            params={"q": keyword, "page": 1, "sort": 1},
                        )
                        logger.info(
                            "digikala category response category=%s q=%r status=%s bytes=%d",
                            category_id, keyword[:40], result.status_code, len(result.content),
                        )
                        if result.status_code >= 400:
                            last_error = f"HTTP {result.status_code} at category {category_id}"
                            continue
                        payload = result.json()
                    except (httpx.HTTPError, ValueError) as exc:
                        last_error = f"category {category_id} {type(exc).__name__}: {str(exc)[:120]}"
                        logger.warning("digikala category request failed category=%s error=%s",
                                       category_id, last_error)
                        continue

                    rows = _rows_from_payload(payload, query, max_price, limit)
                    for row in rows:
                        url = str(row.get("url") or "")
                        if url and url not in seen_urls:
                            seen_urls.add(url)
                            found_rows.append(row)
                            if len(found_rows) >= limit:
                                break
                    if len(found_rows) >= limit:
                        break

                if found_rows:
                    _STATS["direct_ok"] += 1
                    logger.info("digikala category search hit q=%r categories=%d n=%d",
                                query[:50], len(category_pairs), len(found_rows))
                    return found_rows[:limit]

                # Step 3: use Text-Lenz only when Digikala marks the query eligible.
                text_lenz_eligible = bool(data.get("is_text_lenz_eligible"))
                if text_lenz_eligible:
                    try:
                        response = await client.get(text_lenz_url, params={"q": query, "page": 1})
                        logger.info(
                            "digikala text-lenz response status=%s bytes=%d type=%s",
                            response.status_code, len(response.content),
                            response.headers.get("content-type", ""),
                        )
                        response.raise_for_status()
                        payload = response.json()
                        rows = _rows_from_payload(payload, query, max_price, limit)
                        if rows:
                            _STATS["direct_ok"] += 1
                            logger.info("digikala text-lenz hit q=%r n=%d", query[:50], len(rows))
                            return rows
                        last_error = "Text-Lenz eligible but returned no usable product rows"
                    except (httpx.HTTPError, ValueError) as exc:
                        last_error = f"Text-Lenz {type(exc).__name__}: {str(exc)[:120]}"
                else:
                    logger.info("digikala text-lenz skipped: query is not eligible q=%r", query[:50])

        raise RuntimeError(last_error)

    result = await _with_retry(_do, source="digikala", max_attempts=1)
    rows = result if isinstance(result, list) else []
    if not rows:
        logger.warning("digikala API search empty/unavailable q=%r; switching to HTML fallback",
                       query[:60])
        rows = await _digikala_html_fallback(query, max_price, limit)
    return rows
