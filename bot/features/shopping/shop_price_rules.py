"""Shopping helper module — extracted for maintainability."""
from __future__ import annotations
from urllib.parse import urlparse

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

__all__ = ['_digits', '_parse_price', '_looks_like_phone', '_normalize_market_price', '_filter_price_outliers', '_price_from_text', '_currency_and_price', '_normalize_availability', '_domain', '_source_for_url']

def _digits(text: str) -> str:
    return str(text or "").translate(
        str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    )


def _parse_price(value: Any) -> int | None:
    if value is None:
        return None
    s = _digits(str(value)).replace(",", "").replace("٬", "").strip()
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        n = float(m.group(0))
        return int(n) if n > 0 else None
    except Exception:
        return None



# کف/سقف معقول قیمت (تومان) برای فیلتر خطاهای واحد و آگهی‌های خراب
_PRICE_ABS_MIN = 50_000          # زیر این تقریباً همیشه خطاست
_PRICE_ABS_MAX = 2_000_000_000   # بالای این معمولاً ریال خام یا داده خراب است
_PHONE_FLOOR = 8_000_000         # کف معقول گوشی هوشمند نو در بازار ۱۴۰۵
_PHONE_KEYWORDS = (
    "گوشی", "موبایل", "smartphone", "iphone", "آیفون", "galaxy", "redmi",
    "poco", "پوکو", "شیائومی", "xiaomi", "سامسونگ", "samsung", "honor", "آنر",
)


def _looks_like_phone(title: str) -> bool:
    t = str(title or "").lower()
    return any(k in t for k in _PHONE_KEYWORDS)


def _normalize_market_price(raw: Any, title: str = "") -> int | None:
    """نرمال‌سازی قیمت به تومان + رد قیمت‌های غیرواقعی.

    - اگر عدد خیلی بزرگ باشد (احتمال ریال) ÷۱۰ می‌شود.
    - اگر برای گوشی خیلی پایین باشد، رد می‌شود.
    """
    p = _parse_price(raw)
    if p is None:
        return None

    # احتمال قیمت به ریال: اعداد خیلی بزرگ برای کالای معمول
    if p >= 500_000_000:
        p = p // 10
    elif p >= 200_000_000 and _looks_like_phone(title):
        p = p // 10

    if p < _PRICE_ABS_MIN or p > _PRICE_ABS_MAX:
        return None

    # گوشی هوشمند: قیمت‌های خیلی پایین در بازار ۱۴۰۵ معتبر نیستند
    # (مگر مدل‌های خیلی قدیمی/استوک که هنوز هم معمولاً بالای این کف‌اند)
    if _looks_like_phone(title) and p < _PHONE_FLOOR:
        # استثنا: اگر صریحاً لوازم جانبی باشد نه خود گوشی
        low = str(title or "").lower()
        accessory = any(
            x in low
            for x in (
                "قاب", "کاور", "گلس", "محافظ", "شارژر", "کابل", "هندزفری",
                "هدفون", "باتری", "جایگزین", "لوازم", "case", "cover", "glass",
            )
        )
        if not accessory:
            return None

    return int(p)


def _filter_price_outliers(rows: list[dict]) -> list[dict]:
    """حذف قیمت‌های پرت نسبت به میانهٔ نتایج هم‌دسته (مثلاً ÷۱۰ اشتباه)."""
    priced = [r for r in rows if r.get("price")]
    if len(priced) < 4:
        return rows
    prices = sorted(int(r["price"]) for r in priced)
    mid = prices[len(prices) // 2]
    if mid <= 0:
        return rows
    out: list[dict] = []
    for r in rows:
        p = r.get("price")
        if not p:
            out.append(r)
            continue
        # اگر از ۲۰٪ میانه کمتر یا ۵ برابر میانه بیشتر → مشکوک
        if p < mid * 0.20 or p > mid * 5:
            continue
        out.append(r)
    return out if out else rows


def _price_from_text(text: str) -> int | None:
    patterns = (
        r"([0-9۰-۹]{1,3}(?:[,٬][0-9۰-۹]{3}){1,4})\s*(?:تومان|تومن|ت)\b",
        r"([0-9۰-۹]{5,})\s*(?:تومان|تومن|ت)\b",
        r"(?:قیمت|price|قیمت فروش|قیمت نهایی)\s*[:：]?\s*([0-9۰-۹]{5,})",
    )
    for pat in patterns:
        m = re.search(pat, text or "", re.I)
        if m:
            p = _parse_price(m.group(1))
            if p:
                return p
    return None


def _currency_and_price(raw: Any, currency: str = "") -> tuple[int | None, str]:
    p = _parse_price(raw)
    cur = (currency or "").lower()
    if p is not None and ("rial" in cur or "ریال" in cur):
        p = p // 10
        return p, "تومان"
    if p is not None:
        return p, "تومان"
    return None, "تومان"


def _normalize_availability(raw: str) -> str:
    """نرمال‌سازی وضعیت موجودی به مقادیر استاندارد فارسی."""
    t = str(raw or "").strip().lower()
    if not t:
        return ""
    if any(
        x in t
        for x in (
            "instock", "in_stock", "in stock", "موجود", "available",
            "marketable", "httpschema.org/instock", "in_sale", "sale_on",
        )
    ):
        return "موجود"
    if any(
        x in t
        for x in (
            "outofstock", "out_of_stock", "out of stock", "ناموجود", "sold out",
            "httpschema.org/outofstock", "stop_production", "unavailable",
        )
    ):
        return "ناموجود"
    if any(x in t for x in ("preorder", "pre-order", "پیش‌فروش", "پیش فروش")):
        return "پیش‌فروش"
    if any(x in t for x in ("limited", "محدود")):
        return "موجودی محدود"
    # وضعیت‌های خام API را به فارسی نشکن؛ خالی برگردان
    if t in ("marketable", "none", "null", "unknown"):
        return "موجود" if t == "marketable" else ""
    if "/" in t:
        return t.split("/")[-1]
    # از نمایش مقادیر انگلیسی خام خودداری کن
    if re.fullmatch(r"[a-z0-9_\-]+", t):
        return ""
    return raw.strip()[:40]


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc.lower().removeprefix("www.")
    except Exception:
        return ""


def _source_for_url(url: str) -> str:
    d = _domain(url)
    for key, cfg in SOURCES.items():
        if any(x in d for x in cfg["domains"]):
            return key
    return "general"


