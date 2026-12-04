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
    # فقط URL محصول واقعی دیجی‌کالا؛ صفحه جستجو/دسته‌بندی محصول محسوب نمی‌شود.
    from urllib.parse import urlparse
    parsed_link = urlparse(link)
    if (parsed_link.scheme != "https" or parsed_link.hostname not in ("www.digikala.com", "digikala.com")
            or not re.search(r"/product/dkp-\d+", parsed_link.path or "")):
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
        "_price_evidence": "digikala_live_api",
        "_url_verified": True,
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
            "_price_evidence": "digikala_live_html", "_url_verified": True,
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
            x["_price_evidence"] = "digikala_product_jsonld"
            x["_url_verified"] = True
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


async def _digikala_mcp_fallback(query: str, max_price: int, limit: int) -> list[dict]:
    """Fallback via a public read-only adapter for Digikala's live catalogue.

    Native Digikala category/autocomplete routes can be unavailable from some
    hosting regions. This adapter still queries Digikala and returns its
    product URLs; it is only used after native API routes fail.
    """
    endpoint = "https://digikala-mcp.mmdju.workers.dev/mcp"
    arguments: dict[str, Any] = {"query": query, "limit": max(1, min(int(limit or 10), 30))}
    if max_price:
        arguments["max_price_toman"] = int(max_price)
    request_body = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "search_digikala", "arguments": arguments},
    }

    def decode_response(response: httpx.Response) -> Any:
        raw = response.text.strip()
        if not raw:
            return None
        try:
            return response.json()
        except Exception:
            for line in raw.splitlines():
                line = line.strip()
                if line.startswith("data:"):
                    value = line[5:].strip()
                    if value and value != "[DONE]":
                        try:
                            return json.loads(value)
                        except Exception:
                            pass
        return None

    def extract_payload(envelope: Any) -> Any:
        if not isinstance(envelope, dict):
            return envelope
        result = envelope.get("result")
        if not isinstance(result, dict):
            return envelope
        if result.get("isError"):
            raise RuntimeError("Digikala adapter returned an MCP error")
        structured = result.get("structuredContent")
        if isinstance(structured, (dict, list)):
            return structured
        blocks = result.get("content")
        if isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict) or not isinstance(block.get("text"), str):
                    continue
                value = block["text"].strip()
                try:
                    return json.loads(value)
                except Exception:
                    first, last = value.find("{"), value.rfind("}")
                    if first >= 0 and last > first:
                        try:
                            return json.loads(value[first:last + 1])
                        except Exception:
                            continue
        return result

    def find_items(payload: Any) -> list[dict]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if not isinstance(payload, dict):
            return []
        for key in ("items", "products", "results", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                rows = [item for item in value if isinstance(item, dict)]
                if rows:
                    return rows
            elif isinstance(value, dict):
                rows = find_items(value)
                if rows:
                    return rows
        return []

    try:
        async with _SEARCH_SEM:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(22.0, connect=7.0, pool=4.0),
                follow_redirects=True,
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                },
            ) as client:
                response = await client.post(endpoint, json=request_body)
        logger.info("digikala adapter response status=%s bytes=%d type=%s",
                    response.status_code, len(response.content),
                    response.headers.get("content-type", ""))
        response.raise_for_status()
        payload = extract_payload(decode_response(response))
        rows: list[dict] = []
        seen: set[str] = set()
        for item in find_items(payload):
            title = str(item.get("title") or item.get("title_fa") or item.get("name") or "").strip()
            raw_price = item.get("price_toman")
            if raw_price in (None, ""):
                raw_price = item.get("selling_price_tooman")
            if raw_price in (None, ""):
                raw_price = item.get("price")
            price = _parse_price(raw_price)
            if not title or len(title) < 3 or not price:
                continue
            # Adapter price fields are explicitly in Toman; never divide by 10.
            price = _normalize_market_price(price, title)
            if not price or (max_price and price > max_price):
                continue
            if _is_used_listing(title) and not _wants_used(query):
                continue
            url = str(item.get("url") or item.get("product_url") or "").strip()
            if not url:
                pid = item.get("id") or item.get("product_id")
                if pid:
                    url = f"https://www.digikala.com/product/dkp-{pid}/"
            elif url.startswith("/"):
                url = "https://www.digikala.com" + url
            if "digikala.com/product/" not in url:
                continue
            url = url.split("?")[0].rstrip("/") + "/"
            if url in seen:
                continue
            seen.add(url)
            rows.append({
                "title": title, "url": url, "price": price,
                "seller": "دیجی‌کالا", "source": "دیجی‌کالا",
                "availability": _normalize_availability(
                    str(item.get("status") or ("marketable" if item.get("in_stock", True) else "unavailable"))
                ),
                "_verified_direct": True,
                "_price_evidence": "digikala_live_api",
                "_url_verified": True,
            })
            if len(rows) >= limit:
                break
        if rows:
            _STATS["direct_ok"] += 1
            logger.info("digikala adapter hit q=%r n=%d", query[:50], len(rows))
            return rows
        logger.warning("digikala adapter returned no usable products q=%r", query[:50])
    except Exception as exc:
        logger.warning("digikala adapter failed q=%r error=%s: %s",
                       query[:50], type(exc).__name__, str(exc)[:220])
    return []


async def _direct_digikala(query: str, max_price: int, limit: int) -> list[dict]:
    if _circuit_is_open("digikala"):
        # مدار باز: مستقیم سراغ آداپتر زنده، نه HTML کند
        rows = await _digikala_mcp_fallback(query, max_price, limit)
        if rows:
            return rows
        return await _digikala_html_fallback(query, max_price, limit)

    async def _do() -> list[dict]:
        # text-lenz اغلب products=[] برمی‌گرداند؛ v1/v3 از خارج ایران 404/timeout می‌دهند.
        # timeout کوتاه تا سریع به آداپتر سوئیچ کنیم.
        endpoints = (
            "https://api.digikala.com/v1/search/text-lenz/",
            "https://api.digikala.com/v1/search/",
        )
        last_error = ""
        async with _SEARCH_SEM:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(4.0, connect=2.5, pool=2.0),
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
                for endpoint in endpoints:
                    try:
                        r = await client.get(endpoint, params={"q": query, "page": 1})
                    except (httpx.TimeoutException, httpx.TransportError) as exc:
                        last_error = f"{type(exc).__name__}: {str(exc)[:160]}"
                        logger.warning("digikala endpoint transport failure endpoint=%s error=%s",
                                       endpoint, last_error)
                        continue
                    logger.info(
                        "digikala endpoint response endpoint=%s status=%s bytes=%d type=%s",
                        endpoint, r.status_code, len(r.content),
                        r.headers.get("content-type", ""),
                    )
                    if r.status_code >= 400:
                        last_error = f"HTTP {r.status_code} at {endpoint}"
                        continue
                    try:
                        payload = r.json()
                    except Exception as exc:
                        last_error = f"invalid JSON at {endpoint}: {type(exc).__name__}"
                        continue
                    candidates = _collect_product_candidates(payload, max(120, limit * 12))
                    rows = _rows_from_payload(payload, query, max_price, limit)
                    if not rows:
                        try:
                            preview = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))[:2400]
                        except Exception:
                            preview = repr(payload)[:2400]
                        logger.warning("digikala endpoint empty payload endpoint=%s query=%r candidates=%d preview=%s",
                                       endpoint, query[:50], len(candidates), preview)
                    logger.info("digikala endpoint parsed endpoint=%s candidates=%d rows=%d",
                                endpoint, len(candidates), len(rows))
                    if rows:
                        _STATS["direct_ok"] += 1
                        return rows
                    last_error = f"zero product rows at {endpoint}"
        raise RuntimeError(f"all Digikala search endpoints failed: {last_error or 'no response'}")

    result = await _with_retry(_do, source="digikala", max_attempts=1)
    rows = result if isinstance(result, list) else []
    if not rows:
        logger.warning(
            "digikala native API search empty/unavailable q=%r; trying live Digikala search adapter",
            query[:60],
        )
        rows = await _digikala_mcp_fallback(query, max_price, limit)
    if not rows:
        logger.warning("digikala search adapter empty/unavailable q=%r; switching to HTML fallback",
                       query[:60])
        rows = await _digikala_html_fallback(query, max_price, limit)
    return rows
