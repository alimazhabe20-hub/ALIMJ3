"""Shopping helper module — extracted for maintainability."""
from __future__ import annotations

import math
import re
from typing import Any

try:
    from bot.logger import logger
except Exception:  # pragma: no cover
    import logging
    logger = logging.getLogger("rooze_ziba")

from bot.features.shopping.shop_source_maps import (  # noqa: F401
    IRAN_SITES, FOREIGN_ALIASES, IRAN_ALIASES, TRUST, SOURCES,
    _SOURCE_SEARCH_URLS, INSTA_KEYWORDS,
)
from bot.features.shopping.shop_price_rules import *  # noqa: F401,F403
from bot.features.shopping.shop_intent_match import *  # noqa: F401,F403

__all__ = ['_cross_validate_prices', '_value_score', '_budget_profile_line', '_comparison_block', '_ensure_multi_source', '_query_variants', '_rank', '_ordered_source_names', '_diversify_shopping_rows']

def _cross_validate_prices(rows: list[dict]) -> list[dict]:
    """اگر یک مدل در چند منبع باشد، قیمت پرت را جریمه/حذف می‌کند."""
    by_model: dict[str, list[dict]] = {}
    for r in rows:
        mk = r.get("_model_key") or _shopping_model_key(str(r.get("title") or ""))
        if not mk or not r.get("price"):
            continue
        by_model.setdefault(mk, []).append(r)
    flagged: set[int] = set()
    for mk, items in by_model.items():
        if len(items) < 2:
            continue
        prices = sorted(int(x["price"]) for x in items)
        med = prices[len(prices) // 2]
        if med <= 0:
            continue
        for x in items:
            p = int(x["price"])
            # اختلاف بیش از ۳۵٪ از میانه → مشکوک
            if p < med * 0.65 or p > med * 1.35:
                x["_price_outlier"] = True
                x["_score"] = float(x.get("_score", 0)) - 20
            else:
                x["_cross_validated"] = True
                x["_score"] = float(x.get("_score", 0)) + 6
    # حذف outlierهای خیلی بد اگر جایگزین معتبر هست
    out: list[dict] = []
    for r in rows:
        if r.get("_price_outlier") and r.get("_model_key"):
            peers = by_model.get(r["_model_key"] or "", [])
            good = [p for p in peers if not p.get("_price_outlier")]
            if good:
                continue
        out.append(r)
    return out


def _value_score(row: dict, max_price: int, intent: dict) -> float:
    """امتیاز ارزش خرید: بودجه + رجیستری + تأیید + تازگی تقریبی."""
    s = 0.0
    title = str(row.get("title") or "").lower()
    price = row.get("price")
    if price and max_price and max_price > 0:
        ratio = float(price) / float(max_price)
        if intent.get("cheapest_mode"):
            s += max(0, 25 * (1.0 - ratio))
        elif intent.get("suggest_mode"):
            if 0.35 <= ratio <= 0.92:
                s += 28
            elif 0.20 <= ratio < 0.35:
                s += 12
            elif ratio < 0.15:
                s -= 10
        else:
            if 0.25 <= ratio <= 0.95:
                s += 18
    # رجیستری
    if re.search(r"رجیستر(?:ی| شده)?|ثبت[\s‌]?شده", title):
        s += 10
        if intent.get("registry_pref"):
            s += 8
    if re.search(r"غیر\s*رجیستر|بدون\s*رجیستر|not\s*regist", title):
        s -= 12
    if row.get("_verified_direct"):
        s += 6
    if row.get("_cross_validated"):
        s += 5
    if str(row.get("source") or "") == "دیجی‌کالا":
        s += 12
    elif str(row.get("source") or "") == "ترب":
        s += 3
    # تازگی تقریبی از عدد مدل
    if re.search(r"\b(15|14|13|a7|a5|c81|c85|note\s*1[345])\b", title, re.I):
        s += 3
    return s


def _budget_profile_line(max_price: int, intent: dict, rows: list[dict]) -> str:
    if not max_price:
        return ""
    if max_price < 8_000_000:
        tier = "خیلی اقتصادی"
    elif max_price < 20_000_000:
        tier = "اقتصادی"
    elif max_price < 40_000_000:
        tier = "اقتصادی رو به متوسط"
    elif max_price <= 55_000_000:
        tier = "اقتصادی (در بازار فعلی میان‌رده‌ها معمولاً بالاترند)"
    elif max_price < 90_000_000:
        tier = "میان‌رده"
    else:
        tier = "میان‌رده تا بالارده"
    n = len([r for r in rows if r.get("price")])
    brand = intent.get("brand") or "محصول"
    mode = "پیشنهاد ارزش خرید" if intent.get("suggest_mode") else (
        "ارزان‌ترین‌ها" if intent.get("cheapest_mode") else "بهترین تطابق قیمت"
    )
    return (
        f"📌 در بودجه {max_price:,} تومان برای {brand}، بازه بازار فعلی بیشتر "
        f"«{tier}» است | حالت: {mode} | {n} گزینه قیمت‌دار"
    )


def _comparison_block(rows: list[dict], max_n: int = 3) -> list[str]:
    priced = [r for r in rows if r.get("price")]
    if len(priced) < 2:
        return []
    top = priced[:max_n]
    lines = ["", "📋 **مقایسه سریع گزینه‌های برتر**"]
    for i, r in enumerate(top, 1):
        title = str(r.get("title") or "")[:80]
        price = int(r["price"])
        src = r.get("source") or "وب"
        reg = " | رجیستری✅" if re.search(r"رجیستر", title, re.I) else ""
        lines.append(f"{i}. {title}")
        lines.append(f"   💰 {price:,} تومان | 🏪 {src}{reg}")
    return lines


def _ensure_multi_source(rows: list[dict], pool: list[dict], max_results: int) -> list[dict]:
    """حداقل دو فروشگاه در خروجی؛ ترجیحاً دیجی‌کالا + ترب."""
    if not rows:
        return rows
    max_results = max(4, int(max_results or 10))
    preferred = ("دیجی‌کالا", "ترب", "شاپینو")
    used = {r.get("url") for r in rows}
    out = list(rows)

    def _src(r: dict) -> str:
        return str(r.get("source") or "وب")

    sources = {_src(r) for r in out}

    def _add_from(pool_rows: list[dict], want_src: str | None = None, limit_add: int = 3) -> None:
        nonlocal out, used, sources
        cand = [
            r for r in pool_rows
            if r.get("url") not in used
            and (want_src is None or _src(r) == want_src)
        ]
        cand.sort(key=lambda x: (-float(x.get("_score", 0)), x.get("price") or 10**30))
        added = 0
        for r in cand:
            if len(out) >= max_results or added >= limit_add:
                break
            out.append(r)
            used.add(r.get("url"))
            sources.add(_src(r))
            added += 1

    # اگر یکی از منابع اصلی نیست، از pool پر کن
    for pref in preferred:
        if pref not in sources:
            _add_from(pool, want_src=pref, limit_add=3)

    # هنوز فقط یک منبع؟ هر منبع دیگری
    if len(sources) < 2:
        primary = next(iter(sources)) if sources else ""
        _add_from(
            [r for r in pool if _src(r) != primary],
            want_src=None,
            limit_add=max_results,
        )

    # تعادل: اگر یک منبع بیش از حد غالب است، از بقیه اضافه کن
    from collections import Counter
    cnt = Counter(_src(r) for r in out)
    if cnt and len(cnt) >= 1:
        dominant = cnt.most_common(1)[0][0]
        if cnt[dominant] >= max(4, max_results - 1) and len(cnt) < 2:
            _add_from(
                [r for r in pool if _src(r) != dominant],
                want_src=None,
                limit_add=3,
            )
    return out[:max_results]



def _query_variants(query: str, budget: int) -> list[str]:
    q = _clean_query(query)
    variants = [q]
    intent = _shopping_intent(query)
    if budget:
        variants += [f"{q} تا {budget:,} تومان", f"{q} قیمت خرید", f"{q} فروشگاه"]
        # برای بودجه متوسط/بالا مدل‌های میان‌رده و بالارده را هم جستجو کن
        # تا API فقط ارزان‌ترین‌ها را برنگرداند.
        if intent.get("phone") and budget >= 8_000_000:
            brand = (intent.get("brand") or "").lower()
            if brand in ("شیائومی", "xiaomi", "پوکو", "poco") or "شیائومی" in q or "xiaomi" in q.lower():
                if budget >= 30_000_000:
                    variants += [
                        "شیائومی 13T Pro",
                        "Xiaomi 14",
                        "Poco F6 Pro",
                        "Redmi Note 13 Pro",
                    ]
                elif budget >= 15_000_000:
                    variants += [
                        "Redmi Note 13",
                        "Poco X6",
                        "شیائومی 13T",
                    ]
                else:
                    variants += ["Redmi Note 12", "Poco X5"]
            elif brand in ("سامسونگ", "samsung") or "سامسونگ" in q:
                if budget >= 30_000_000:
                    variants += ["Galaxy A55", "Galaxy S23 FE", "Galaxy A35"]
                else:
                    variants += ["Galaxy A25", "Galaxy A15"]
            elif brand in ("اپل", "apple", "آیفون") or "آیفون" in q or "iphone" in q.lower():
                variants += ["iPhone 13", "iPhone 14", "آیفون ۱۳"]
    else:
        variants += [f"{q} قیمت", f"{q} خرید", f"{q} فروشگاه"]
    out: list[str] = []
    seen: set[str] = set()
    for x in variants:
        x = " ".join(x.split())
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out[:6]


def _rank(rows: list[dict], query: str, max_price: int) -> list[dict]:
    intent = _shopping_intent(query)
    seen_urls: set[str] = set()
    best_by_model_source: dict[tuple[str, str], dict] = {}
    out: list[dict] = []
    for x in rows:
        url = str(x.get("url") or "").strip()
        if not url or url in seen_urls or not _valid_product_url(url, str(x.get("source") or "")):
            continue
        seen_urls.add(url)
        title = str(x.get("title") or "")
        price = x.get("price")
        if not _shopping_product_match(x, query, intent):
            continue
        if max_price and price and int(price) > int(max_price):
            continue
        # ترجیح موجود بودن
        avail = str(x.get("availability") or "")
        if avail == "ناموجود":
            continue
        rel = _relevance(title, query)
        # آستانه پایین‌تر برای غیرموبایل؛ اگر نوع خاص (کارگو/جین) باشد سخت‌گیرانه‌تر
        try:
            must = _product_must_tokens(query)
        except Exception:
            must = []
        if intent.get("phone"):
            _rel_min = 15
        elif must:
            _rel_min = 18
        else:
            _rel_min = 8
        if (
            rel < _rel_min
            and not (
                intent.get("phone")
                and intent.get("brand")
                and _shopping_brand_match(title, intent.get("brand"))
            )
        ):
            continue
        model = _shopping_model_key(title)
        src = str(x.get("source") or "وب")
        trust = TRUST.get(src, 60)
        score = (
            rel
            + trust * 0.18
            + (18 if price and max_price and price <= max_price else 5 if price else 0)
        )
        if x.get("_verified_direct"):
            score += 8
        if avail == "موجود":
            score += 4
        # برای بودجه بالا: ترجیح بازه معقول (نه فقط ارزان‌ترین)
        # اگر کاربر سقف ۵۰ میلیون گذاشته، مدل ۳ میلیونی «بهترین» نیست.
        if price and max_price and max_price >= 8_000_000:
            ratio = float(price) / float(max_price)
            if intent.get("cheapest_mode"):
                score += max(0, 20 * (1.0 - ratio))
            elif 0.25 <= ratio <= 0.95:
                score += 22
            elif 0.12 <= ratio < 0.25:
                score += 8
            elif ratio < 0.08:
                score -= 12
            low = title.lower()
            if price < 6_000_000 and any(
                k in low for k in ("13t pro", "14 pro", "14 ultra", "s23", "s24", "iphone 14", "iphone 15")
            ):
                score -= 25
        # Value score + رجیستری
        score += _value_score(
            {"title": title, "price": price, "source": src,
             "_verified_direct": x.get("_verified_direct"),
             "_cross_validated": x.get("_cross_validated")},
            max_price,
            intent,
        )
        x["_score"] = score
        x["_model_key"] = model
        if model:
            k = (model, src)
            prev = best_by_model_source.get(k)
            if prev is None or (
                bool(x.get("_verified_direct")),
                -(int(price or 10**30)),
                float(score),
            ) > (
                bool(prev.get("_verified_direct")),
                -(int(prev.get("price") or 10**30)),
                float(prev.get("_score", 0)),
            ):
                best_by_model_source[k] = x
        else:
            out.append(x)
    out.extend(best_by_model_source.values())
    # با بودجه بالا اول امتیاز، بعد نزدیکی به میانه بودجه؛ وگرنه ارزان‌تر
    if max_price and max_price >= 8_000_000:
        target = max_price * 0.55

        def _sort_key(x):
            p = x.get("price") or 0
            return (-float(x.get("_score", 0)), abs(p - target), p)

        out.sort(key=_sort_key)
    else:
        # اولویت قطعی منبع: دیجی‌کالا، سپس ترب؛ امتیاز و قیمت درون هر منبع.
        source_priority = {"دیجی‌کالا": 0, "ترب": 1}
        out.sort(key=lambda x: (
            source_priority.get(str(x.get("source") or ""), 50),
            -float(x.get("_score", 0)),
            x.get("price") or 10**30,
        ))
    return out



def _ordered_source_names(source_counts: dict[str, int]) -> list[str]:
    """ترتیب نمایش منابع: دیجی‌کالا → ترب → بقیه."""
    rank = {"دیجی‌کالا": 0, "ترب": 1}
    return sorted(source_counts.keys(), key=lambda s: (rank.get(s, 50), s))

def _diversify_shopping_rows(
    rows: list[dict], max_results: int = 10, max_per_source: int = 2
) -> list[dict]:
    """نتایج را با اولویت دیجی‌کالا، سپس ترب، سپس بقیه پخش می‌کند."""
    if not rows:
        return []
    # اولویت صریح: دیجی‌کالا اول، ترب دوم
    priority = {"دیجی‌کالا": 0, "ترب": 1}

    def _src_rank(row: dict) -> tuple:
        src = str(row.get("source") or "وب")
        return (priority.get(src, 50), -float(row.get("_score", 0)), row.get("price") or 10**30)

    ordered = sorted(rows, key=_src_rank)
    result: list[dict] = []
    counts: dict[str, int] = {}
    used_urls: set[str] = set()

    def _cap_for(src: str) -> int:
        # به دیجی‌کالا سهم بیشتر بده، بعد ترب
        if src == "دیجی‌کالا":
            return max(max_per_source, 4)
        if src == "ترب":
            return max(max_per_source, 3)
        return max_per_source

    # دور اول: حداقل یکی از هر منبع (با اولویت دیجی‌کالا)
    for row in ordered:
        url = str(row.get("url") or "").strip()
        src = str(row.get("source") or "وب")
        if not url or url in used_urls or counts.get(src, 0) >= 1:
            continue
        used_urls.add(url)
        counts[src] = counts.get(src, 0) + 1
        result.append(row)
        if len(result) >= max_results:
            return result
    # دور دوم: پر کردن ظرفیت با اولویت همان ترتیب
    for row in ordered:
        url = str(row.get("url") or "").strip()
        src = str(row.get("source") or "وب")
        if not url or url in used_urls or counts.get(src, 0) >= _cap_for(src):
            continue
        used_urls.add(url)
        counts[src] = counts.get(src, 0) + 1
        result.append(row)
        if len(result) >= max_results:
            return result
    return result


# ---------------------------------------------------------------------------
# History & alerts
# ---------------------------------------------------------------------------
