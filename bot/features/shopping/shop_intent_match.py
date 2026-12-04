"""Shopping helper module — extracted for maintainability."""
from __future__ import annotations
import hashlib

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

__all__ = ['_clean_title', '_clean_query', '_product_must_tokens', '_title_has_product_token', '_fa_word_number', '_budget', '_foreign_requested', '_explicit_domain', '_exclusive_store', '_tokens', '_relevance', '_cache_key', '_shopping_intent', '_shopping_brand_match', '_wants_used', '_is_used_listing', '_shopping_product_match', '_shopping_model_key', '_requested_material', '_is_synthetic_leather', '_is_explicit_natural_leather', '_valid_product_url']

def _clean_title(title: str) -> str:
    title = re.sub(r"\s+", " ", title or "").strip()
    return title[:240]


def _clean_query(text: str) -> str:
    q = str(text or "").strip().replace("ي", "ی").replace("ك", "ک")
    q = re.sub(r"[\u200c\u200f\u200e]", " ", q)
    # حذف خطاب به ربات و تریگرها
    q = re.sub(
        r"(?:^|\s)(?:@?[A-Za-z0-9_]{3,}|ربات|بات|هوشمند|دستیار)(?:\s|$)",
        " ",
        q,
        flags=re.I,
    )
    q = re.sub(
        r"(?:لطفاً|لطفا|میشه|میخوام|می\s*خوام|برام|برای\s*من|ببین|"
        r"پیدا\s*کن(?:ید)?|پیدا کن|جستجو کن|جستجو|بگرد|بگردون|دنبال|"
        r"پیدا\s*کن\s*برام|خرید|بخر|بخرم|قیمت|نرخ|چنده|چقدر|فروشگاه|فروشنده|"
        r"لینک|مقایسه|ارزان(?:ترین)?|بهترین|پیشنهاد|موجودی|موجود|چی\s*بخرم|چه\s*بخرم|"
        r"می\s*تونی|میتونی|می‌تونی|بهم|به\s*من|"
        r"میگردم|می‌گردم|می\s*گردم|میخوام|می‌خوام|میخواهم|می‌خواهم|"
        r"دنبال(?:\s*یک|\s*یه)?|گشتم|بگرد|بگردون)",
        " ",
        q,
        flags=re.I,
    )
    q = re.sub(r"(?:سایت|فروشگاه)\s+(?:خارجی|های خارجی|های ایرانی|ایرانی)", " ", q, flags=re.I)
    q = re.sub(
        r"(?:فقط\s*)?(?:از\s*)?(?:تو\s*|در\s*|روی\s*|داخل\s*)?"
        r"(?:دیجی\s*کالا|دیجی‌کالا|دیجیکالا|digikala|ترب|torob|شاپینو|shopino|"
        r"تکنولایف|اسنپ\s*شاپ|ایمالز)",
        " ",
        q,
        flags=re.I,
    )
    # بودجه عددی: زیر 550 هزار / تا 2 میلیون
    q = re.sub(
        r"(?:زیر|تا|حداکثر|حدود|حد|بودجه)\s*"
        r"[\d۰-۹٠-٩]+(?:[.,٬][\d۰-۹٠-٩]+)?\s*"
        r"(?:هزار|میلیون|میلیارد|م|تومان|تومن)?",
        " ",
        q,
        flags=re.I,
    )
    # بودجه کلمه‌ای: زیر سه میلیون / تا پانصد هزار
    q = re.sub(
        r"(?:زیر|تا|حداکثر|حدود|حد|بودجه)\s*"
        r"(?:نیم|نصفه|یک|یه|دو|سه|چهار|چار|پنج|شش|شیش|هفت|هشت|نه|ده|"
        r"یازده|دوازده|سیزده|پانزده|بیست|سی|چهل|پنجاه|شصت|هفتاد|هشتاد|نود|صد|"
        r"دویست|سیصد|چهارصد|پانصد|ششصد|هفتصد|هشتصد|نهصد)"
        r"(?:\s*و\s*نیم)?\s*"
        r"(?:هزار|میلیون|میلیارد)\s*(?:تومان|تومن)?",
        " ",
        q,
        flags=re.I,
    )
    q = re.sub(r"(?:زیر|تا|حداکثر|بودجه)\s*(?:هزار|میلیون|میلیارد|تومان|تومن)\b", " ", q, flags=re.I)
    q = re.sub(r"\b\d+[.,٬]?\d*\s*(?:هزار|میلیون|میلیارد)\s*(?:تومان|تومن)?\b", " ", q, flags=re.I)
    q = re.sub(r"https?://\S+", " ", q)
    q = re.sub(r"\s+", " ", q).strip(" ؟?!،,")
    return q or str(text or "").strip()


_FA_NUM_WORDS = {
    "نیم": 0.5, "نصفه": 0.5,
    "یک": 1, "یه": 1,
    "دو": 2, "سه": 3, "چهار": 4, "چار": 4,
    "پنج": 5, "شش": 6, "شیش": 6,
    "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,
    "یازده": 11, "دوازده": 12, "سیزده": 13, "پانزده": 15,
    "بیست": 20, "سی": 30, "چهل": 40, "پنجاه": 50,
    "شصت": 60, "هفتاد": 70, "هشتاد": 80, "نود": 90, "صد": 100,
    "دویست": 200, "سیصد": 300, "چهارصد": 400, "پانصد": 500,
    "ششصد": 600, "هفتصد": 700, "هشتصد": 800, "نهصد": 900,
}


def _fa_word_number(word: str) -> float | None:
    w = str(word or "").strip().replace("ي", "ی").replace("ك", "ک")
    if w in _FA_NUM_WORDS:
        return float(_FA_NUM_WORDS[w])
    return None


def _budget(text: str) -> int:
    """استخراج سقف بودجه به تومان (رقم و عدد کلمه‌ای فارسی)."""
    raw = _digits(text).replace(",", "").replace("٬", "")
    # میلیون عددی
    m = re.search(
        r"(?:بودجه|تا|زیر|حداکثر|حدود|حد)\s*(\d+(?:\.\d+)?)\s*(?:میلیون|م)\b",
        raw,
        re.I,
    )
    if not m:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:میلیون|م)\s*(?:تومان|تومن)?", raw, re.I)
    if m:
        try:
            n = float(m.group(1)) * 1_000_000
            if n >= 100_000:
                return int(n)
        except Exception:
            pass
    # هزار عددی
    m = re.search(
        r"(?:بودجه|تا|زیر|حداکثر|حدود|حد)?\s*(\d{1,5})\s*هزار\s*(?:تومان|تومن)?",
        raw,
        re.I,
    )
    if m:
        try:
            n = float(m.group(1)) * 1_000
            if n >= 50_000:
                return int(n)
        except Exception:
            pass
    # عدد کامل
    m = re.search(
        r"(?:بودجه|تا|زیر|حداکثر|حدود|حد)\s*(\d{5,})\s*(?:تومان|تومن)?",
        raw,
        re.I,
    )
    if m:
        try:
            n = float(m.group(1))
            if n >= 100_000:
                return int(n)
        except Exception:
            pass
    m = re.search(r"(\d{5,})\s*(?:تومان|تومن)\b", raw, re.I)
    if m:
        try:
            n = float(m.group(1))
            if n >= 100_000:
                return int(n)
        except Exception:
            pass
    # محاوره: زیر 700 تومن → 700 هزار
    m = re.search(
        r"(?:بودجه|تا|زیر|حداکثر|حدود|حد)\s*(\d{2,4})\s*(?:تومان|تومن)\b",
        raw,
        re.I,
    )
    if m:
        try:
            n = float(m.group(1))
            if 10 <= n < 10_000:
                n *= 1_000
            if n >= 50_000:
                return int(n)
        except Exception:
            pass

    # کلمه‌ای: زیر سه میلیون / تا دو میلیون / زیر پانصد هزار
    raw_fa = str(text or "").replace("ي", "ی").replace("ك", "ک")
    m = re.search(
        r"(?:بودجه|تا|زیر|حداکثر|حدود|حد)\s*"
        r"(نیم|نصفه|یک|یه|دو|سه|چهار|چار|پنج|شش|شیش|هفت|هشت|نه|ده|"
        r"یازده|دوازده|سیزده|پانزده|بیست|سی|چهل|پنجاه|شصت|هفتاد|هشتاد|نود|صد)"
        r"(?:\s*و\s*نیم)?"
        r"\s*(میلیون|میلیارد|هزار)\s*(?:تومان|تومن)?",
        raw_fa,
        re.I,
    )
    if m:
        num = _fa_word_number(m.group(1))
        if num is not None:
            unit = m.group(2)
            mult = {"میلیارد": 1_000_000_000, "میلیون": 1_000_000, "هزار": 1_000}[unit]
            n = float(num) * mult
            # سه و نیم میلیون
            if re.search(
                re.escape(m.group(1)) + r"\s*و\s*نیم\s*" + re.escape(unit),
                raw_fa,
            ):
                n = (float(num) + 0.5) * mult
            if n >= 50_000:
                return int(n)
    return 0


def _foreign_requested(text: str) -> bool:
    q = str(text or "").lower()
    markers = (
        "سایت خارجی", "سایت‌های خارجی", "سایت های خارجی", "بازار جهانی",
        "منابع خارجی", "بین‌المللی", "بین المللی", "خارجی",
        "amazon", "آمازون", "ebay", "ایبی", "aliexpress", "علی اکسپرس",
        "walmart", "best buy", "etsy", "newegg", "noon", "temu", "shein",
    )
    return any(x in q for x in markers)


def _explicit_domain(text: str) -> str:
    raw = str(text or "")
    q_low = raw.lower().replace("ي", "ی").replace("ك", "ک")
    q_compact = re.sub(r"[\s\u200c]+", "", q_low)
    pairs = sorted({**IRAN_ALIASES, **FOREIGN_ALIASES}.items(), key=lambda x: -len(x[0]))
    for alias, domain in pairs:
        a_low = alias.lower()
        a_compact = re.sub(r"[\s\u200c]+", "", a_low)
        if a_compact and a_compact in q_compact:
            return domain
        if a_low in q_low:
            return domain
    m = re.search(r"(?:https?://)?(?:www\.)?([a-z0-9][a-z0-9.-]+\.[a-z]{2,})(?:/[^\s]*)?", q_low)
    return m.group(1).lower().rstrip(".") if m else ""


def _exclusive_store(text: str) -> bool:
    """کاربر صریحاً فقط یک فروشگاه خواسته؟"""
    q = str(text or "").lower().replace("ي", "ی").replace("ك", "ک")
    return bool(
        re.search(
            r"فقط\s*(?:از|تو|در|روی|داخل)?\s*(?:دیجی|ترب|تکنولایف|اسنپ)|"
            r"فقط\s*دیجی|"
            r"(?:از|تو|در|روی|داخل)\s*(?:دیجی\s*کالا|دیجی‌کالا|دیجیکالا|digikala|ترب|torob|شاپینو|shopino|تکنولایف)|"
            r"از\s*همان\s*دیجی|همون\s*دیجی|"
            r"only\s*digikala|only\s*torob|only\s*shopino",
            q,
            re.I,
        )
    )



def _tokens(text: str) -> set[str]:
    # مردانه/زنانه stop نباشند — برای پوشاک و کفش ضروری‌اند
    stop = {
        "برای", "من", "یک", "یه", "تا", "تومان", "تومن", "قیمت", "خرید",
        "مناسب", "بهترین", "ارزان", "پیدا", "کن", "برام", "میخوام", "می‌خوام",
    }
    return {x for x in re.findall(r"[\wآ-ی]{2,}", str(text or "").lower()) if x not in stop}


def _relevance(title: str, query: str) -> float:
    qt = _tokens(query)
    tt = _tokens(title)
    if not qt:
        return 0.0
    aliases = {
        "شیائومی": "xiaomi", "xiaomi": "xiaomi",
        "ردمی": "redmi", "redmi": "redmi",
        "پوکو": "poco", "poco": "poco",
        "سامسونگ": "samsung", "samsung": "samsung",
        "اپل": "apple", "apple": "apple",
        "آیفون": "iphone", "iphone": "iphone",
        "آنر": "honor", "honor": "honor",
        "کارگو": "cargo", "cargo": "cargo",
        "جین": "jeans", "jeans": "jeans",
        "جاگر": "jogger", "jogger": "jogger",
    }
    nq = {aliases.get(x, x) for x in qt}
    nt = {aliases.get(x, x) for x in tt}
    overlap = len(nq & nt) / max(1, len(nq))
    phrase = 25.0 if _clean_query(query).lower() in title.lower() else 0.0
    # پاداش توکن‌های خاص محصول
    bonus = 0.0
    for t in _product_must_tokens(query):
        if _title_has_product_token(title, t) or t in title.lower():
            bonus += 20.0
        else:
            bonus -= 15.0
    return overlap * 100 + phrase + bonus


def _cache_key(query: str, source: str, max_price: int, foreign: bool) -> str:
    raw = f"{query}|{source}|{max_price}|{foreign}".lower()
    return hashlib.sha1(raw.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Intent / product matching
# ---------------------------------------------------------------------------
_PHONE_POSITIVE = {
    "گوشی", "موبایل", "smartphone", "iphone", "آیفون", "اندروید", "android",
    "galaxy", "redmi", "poco", "پوکو", "pixel", "honor", "oneplus", "nokia",
    "شیائومی", "xiaomi", "سامسونگ", "samsung", "هواوی", "huawei", "realme", "ریلمی",
}
_PHONE_FEATURE_NEGATIVE = {
    "105", "106", "110", "150", "225", "3310", "simple", "feature phone",
    "دکمه‌ای", "دکمه ای", "دکمه‌اي", "ساده", "کیبوردی", "کیبورد دار", "کیبورددار",
}
_XIAOMI_WORDS = {"شیائومی", "xiaomi", "mi", "redmi", "poco", "پوکو", "ردمی"}
_SAMSUNG_WORDS = {"سامسونگ", "samsung", "galaxy"}
_BRAND_WORDS = {
    "شیائومی": _XIAOMI_WORDS, "xiaomi": _XIAOMI_WORDS,
    "سامسونگ": _SAMSUNG_WORDS, "samsung": _SAMSUNG_WORDS,
    "اپل": {"اپل", "apple", "iphone", "آیفون"}, "apple": {"اپل", "apple", "iphone", "آیفون"},
    "آنر": {"آنر", "honor"}, "honor": {"آنر", "honor"},
    "پوکو": {"پوکو", "poco"}, "poco": {"پوکو", "poco"},
}


def _shopping_intent(raw: str) -> dict:
    q = str(raw or "").strip().replace("ي", "ی").replace("ك", "ک")
    q_low = q.lower()
    q_low = re.sub(
        r"^\s*نه[،,:؛\s]+(?=(گوشی|موبایل|شیائومی|سامسونگ|پوکو|آیفون|iphone|xiaomi))",
        "",
        q_low,
        flags=re.I,
    )
    phone = bool(
        re.search(
            r"گوشی|موبایل|اسمارت\s*فون|smart\s*phone|smartphone|iphone|آیفون|"
            r"شیائومی|xiaomi|سامسونگ|samsung|پوکو|poco|redmi|ردمی|honor|oneplus|pixel",
            q_low,
            re.I,
        )
    )
    touch = bool(
        re.search(
            r"گوشی\s*(?:لمسی|هوشمند)|موبایل\s*(?:لمسی|هوشمند)|لمسی|smartphone|"
            r"اسمارت\s*فون|هوشمند",
            q_low,
            re.I,
        )
    )
    non_touch = bool(
        re.search(r"غیر\s*لمسی|غیرلمسی|دکمه(?:ای|‌ای)|ساده|کیبوردی|feature\s*phone", q_low, re.I)
    )
    brand = ""
    for b in (
        "شیائومی", "xiaomi", "سامسونگ", "samsung", "اپل", "apple",
        "آیفون", "iphone", "honor", "آنر", "پوکو", "poco", "ردمی", "redmi",
        "هواوی", "huawei", "نوکیا", "nokia", "ریلمی", "realme", "گلکسی", "galaxy",
        "لپ‌تاپ", "لپتاپ", "laptop", "مک‌بوک", "macbook",
    ):
        if b.lower() in q_low:
            brand = b
            break
    # لینک محصول در متن
    links = re.findall(r'https?://[^\s<>"\']+', q, flags=re.I)
    # بودجه
    budget = 0
    try:
        budget = int(_budget(q) or 0)
    except Exception:
        budget = 0
    # مدل تقریبی (کدهایی مثل A55, Note 13, HY510, 13T)
    model = ""
    mm = re.search(
        r"\b((?:note|redmi|poco|galaxy|iphone|ipad)?\s*[a-z]{0,6}\s*\d{1,4}[a-z]{0,3})\b",
        q_low,
        re.I,
    )
    if mm:
        model = re.sub(r"\s+", " ", mm.group(1)).strip()
    cheapest_mode = bool(
        re.search(r"ارزان(?:\s*ترین)?|کمترین\s*قیمت|cheap(?:est)?", q_low, re.I)
    )
    suggest_mode = bool(
        re.search(
            r"بهترین|پیشنهاد|چی\s*بخر|چه\s*بخر|مناسب|ارزش\s*خرید|value|"
            r"راهنما|کدام|کدوم",
            q_low,
            re.I,
        )
    )
    compare_mode = bool(
        re.search(r"مقایسه|فرق|تفاوت|versus|\bvs\b|در\s*برابر|یا\s+", q_low, re.I)
    )
    if not cheapest_mode and not suggest_mode:
        if re.search(r"(?:تا|زیر|بودجه|حداکثر)\s*[0-9۰-۹]", q_low) or budget:
            suggest_mode = True
    registry_pref = bool(
        re.search(r"رجیستر|رجیستری|ثبت\s*شده|ثبت‌شده", q_low, re.I)
    )
    return {
        "phone": phone,
        "touch": touch and not non_touch,
        "non_touch": non_touch,
        "brand": brand,
        "model": model,
        "budget": budget,
        "links": links,
        "cheapest_mode": cheapest_mode,
        "suggest_mode": suggest_mode and not cheapest_mode,
        "compare_mode": compare_mode,
        "registry_pref": registry_pref,
    }


def _shopping_brand_match(text: str, brand: str) -> bool:
    if not brand:
        return True
    low = str(text or "").lower()
    words = _BRAND_WORDS.get(brand, {brand})
    return any(w.lower() in low for w in words)


def _wants_used(query: str) -> bool:
    """کاربر صریحاً استوک/کارکرده خواسته؟"""
    q = str(query or "").lower()
    return bool(
        re.search(
            r"استوک|کارکرده|دست\s*دوم|دست‌دوم|used|refurbished|بازسازی|"
            r"در حد نو|درحد نو|آکبند\s*نمو?ده",
            q,
            re.I,
        )
    )


def _is_used_listing(text: str) -> bool:
    t = str(text or "").lower()
    return bool(
        re.search(
            r"استوک|کارکرده|دست\s*دوم|دست‌دوم|used|refurbished|"
            r"بازسازی|در حد نو|درحد نو|آکبند\s*نمو?ده|بدون\s*جعبه|"
            r"جعبه\s*باز|open\s*box|stock",
            t,
            re.I,
        )
    )



# نوع محصول خاص (برای جلوگیری از «بنگال» وقتی کاربر «کارگو» خواسته)
_GENERIC_PRODUCT_TOKENS = {
    "شلوار", "لباس", "کفش", "کیف", "کاپشن", "مانتو", "پیراهن", "تیشرت", "تی‌شرت",
    "مردانه", "زنانه", "بچگانه", "بچه‌گانه", "مدل", "پک", "عددی", "جفت", "ست",
    "اصل", "جدید", "خرید", "فروش", "تومان", "تومن", "سایز", "رنگ", "مشکی", "سفید",
    "آبی", "سبز", "قرمز", "کوتاه", "بلند", "زمستانی", "تابستانی", "بهاره",
}
_PRODUCT_TYPE_SYNONYMS = {
    "کارگو": {"کارگو", "cargo", "cargos", "کارگوئی"},
    "cargo": {"کارگو", "cargo", "cargos", "کارگوئی"},
    "بنگال": {"بنگال", "bengal"},
    "جاگر": {"جاگر", "jogger", "joggers", "جاگرز"},
    "اسلش": {"اسلش", "slush", "slash"},
    "جین": {"جین", "jeans", "لی", "لی‌وایز", "levis"},
    "کتان": {"کتان", "cotton"},
    "مام‌استایل": {"مام", "مام‌استایل", "momstyle", "mom"},
    "بگ": {"بگ", "baggy"},
    "کاپشن": {"کاپشن", "jacket", "کاپشن‌دار"},
    "هودی": {"هودی", "hoodie", "هودی‌دار"},
    "سوییشرت": {"سوییشرت", "سویشرت", "sweatshirt"},
    "مانتو": {"مانتو", "manto"},
    "کفش": {"کفش", "shoe", "sneakers", "کتونی", "کتانی"},
    "کتونی": {"کتونی", "کتانی", "sneakers", "sneaker"},
}


def _product_must_tokens(query: str) -> list[str]:
    """توکن‌های خاص محصول که باید در عنوان دیده شوند (نه کلمات خیلی عمومی)."""
    q = _clean_query(query)
    toks = []
    for t in _tokens(q):
        if len(t) < 3:
            continue
        if t in _GENERIC_PRODUCT_TOKENS:
            continue
        # عدد خالص بودجه نباشد
        if t.isdigit():
            continue
        toks.append(t)
    # اولویت با کلیدواژه‌های نوع محصول شناخته‌شده
    ranked = []
    for t in toks:
        if t in _PRODUCT_TYPE_SYNONYMS or any(t in syns for syns in _PRODUCT_TYPE_SYNONYMS.values()):
            ranked.insert(0, t)
        else:
            ranked.append(t)
    # یکتا
    seen = set()
    out = []
    for t in ranked:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:8]


def _title_has_product_token(text: str, token: str) -> bool:
    low = str(text or "").lower().replace("ي", "ی").replace("ك", "ک")
    syns = _PRODUCT_TYPE_SYNONYMS.get(token, {token})
    return any(s.lower() in low for s in syns if s)



def _requested_material(query: str) -> str:
    q = str(query or "").lower().replace("ي", "ی").replace("ك", "ک")
    if re.search(r"چرم\s*(?:طبیعی|اصل)|طبیعی\s*چرم|چرم\s*گاوی|تمام\s*چرم", q):
        return "natural_leather"
    if re.search(r"چرم\s*(?:مصنوعی|صنعتی)|مصنوعی\s*چرم|\b(?:pu|pvc)\b", q):
        return "synthetic_leather"
    return ""


def _is_synthetic_leather(text: str) -> bool:
    t = str(text or "").lower().replace("ي", "ی").replace("ك", "ک")
    return bool(re.search(
        r"چرم\s*(?:مصنوعی|صنعتی)|مصنوعی\s*چرم|\bpu\b|\bpvc\b|\bpolyurethane\b|\bپلی\s*اورتان\b|\bترمو\b",
        t, re.I,
    ))


def _is_explicit_natural_leather(text: str) -> bool:
    t = str(text or "").lower().replace("ي", "ی").replace("ك", "ک")
    return bool(re.search(
        r"چرم\s*(?:طبیعی|اصل)|طبیعی\s*چرم|چرم\s*گاوی|تمام\s*چرم|\bgenuine\s+leather\b|\breal\s+leather\b",
        t, re.I,
    ))


def _valid_product_url(url: str, source: str = "") -> bool:
    from urllib.parse import urlparse
    try:
        parsed = urlparse(str(url or "").strip())
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            return False
        path = parsed.path or "/"
        src = str(source or "").replace("\u200c", "").strip().lower()
        if "دیجی" in src or host.endswith("digikala.com"):
            return host == "digikala.com" and bool(re.search(r"/product/dkp-\d+", path))
        if "ترب" in src or host.endswith("torob.com"):
            return host == "torob.com" and bool(re.search(r"^/p/[a-z0-9-]+/?$", path, re.I))
        return bool(parsed.netloc and path not in ("", "/"))
    except Exception:
        return False

def _shopping_product_match(row: dict, query: str, intent: dict) -> bool:
    title = str(row.get("title") or "")
    snippet = str(row.get("snippet") or "")
    text = f"{title} {snippet}".lower().replace("ي", "ی").replace("ك", "ک")
    # پیش‌فرض: استوک/کارکرده حذف شود مگر کاربر صریحاً بخواهد
    if _is_used_listing(text) and not _wants_used(query):
        return False
    if intent.get("phone"):
        positive = any(x in text for x in _PHONE_POSITIVE)
        if not positive:
            return False
        if intent.get("touch") and any(x in text for x in _PHONE_FEATURE_NEGATIVE):
            if not any(
                x in text
                for x in ("smartphone", "اسمارت", "هوشمند", "android", "اندروید", "iphone", "آیفون")
            ):
                return False
    if intent.get("brand") and not _shopping_brand_match(text, intent["brand"]):
        return False

    # جنس‌های صریح، شرط قطعی هستند؛ نتیجه‌ای که جنس آن نامشخص است
    # نباید به‌عنوان جنس درخواستی کاربر معرفی شود.
    material = _requested_material(query)
    if material == "natural_leather":
        if _is_synthetic_leather(text) or not _is_explicit_natural_leather(text):
            return False
    elif material == "synthetic_leather":
        if _is_explicit_natural_leather(text) or not _is_synthetic_leather(text):
            return False

    # پوشاک/کالای خاص: اگر کاربر نوع مشخص گفته (کارگو، جین، …) عنوان باید همان را داشته باشد
    must = _product_must_tokens(query)
    if must and not intent.get("phone"):
        hits = sum(1 for t in must if _title_has_product_token(text, t) or t in text)
        # حداقل یک توکن خاص؛ اگر چند تا بود حداقل نصف
        need = 1 if len(must) == 1 else max(1, (len(must) + 1) // 2)
        if hits < need:
            return False
        # اگر صریحاً کارگو خواسته، بنگال/جذبِ بدون کارگو رد شود
        if any(t in ("کارگو", "cargo") for t in must):
            if not _title_has_product_token(text, "کارگو"):
                return False
    return True


def _shopping_model_key(title: str) -> str:
    """کلید پایدار مدل — ظرفیت، رم، رنگ و تعداد سیم‌کارت حذف می‌شوند."""
    t = str(title or "").lower().replace("ي", "ی").replace("ك", "ک")
    # حذف کلمات عمومی
    t = re.sub(
        r"\b(گوشی|موبایل|mobile|phone|smartphone|اسمارت\s*فون|"
        r"شیائومی|xiaomi|سامسونگ|samsung|اپل|apple)\b",
        " ",
        t,
    )
    # ظرفیت / رم / حافظه
    t = re.sub(r"\b\d+\s*/\s*\d+\s*(?:gb|گیگ|گیگابایت)?\b", " ", t, flags=re.I)
    t = re.sub(r"\b\d+\s*(?:gb|گیگ|گیگابایت|گیک|مگابایت|mb|گ|tb|ترابایت)\b", " ", t, flags=re.I)
    t = re.sub(r"\b(?:رم|ram|حافظه|storage|internal)\s*\d+\b", " ", t, flags=re.I)
    t = re.sub(r"\b\d+\s*(?:رم|ram)\b", " ", t, flags=re.I)
    # سیم‌کارت و شبکه
    t = re.sub(r"\b(?:دو|2|تک|یک)\s*سیم(?:\s*کارت)?\b", " ", t, flags=re.I)
    t = re.sub(r"\b(?:4g|5g|lte|volte)\b", " ", t, flags=re.I)
    # رنگ‌های رایج
    t = re.sub(
        r"\b(?:مشکی|سیاه|سفید|آبی|سبز|قرمز|صورتی|بنفش|خاکستری|طلایی|نقره‌ای|"
        r"black|white|blue|green|red|pink|purple|gray|grey|gold|silver)\b",
        " ",
        t,
        flags=re.I,
    )
    # رجیستری / گارانتی / نسخه
    t = re.sub(
        r"\b(?:رجیستر|رجیستری|گارانتی|ضمانت|نسخه|ویرایش|edition|global|china)\b",
        " ",
        t,
        flags=re.I,
    )
    t = re.sub(r"[^\wآ-ی]+", " ", t)
    stop = {
        "مدل", "ظرفیت", "حافظه", "داخلی", "تومان", "با", "و", "برای",
        "رنگ", "رم", "ram", "خرید", "فروش", "جدید", "اصل",
    }
    toks = [x for x in t.split() if x not in stop and len(x) >= 2]
    return " ".join(toks[:10])


# ---------------------------------------------------------------------------
# JSON-LD & page inspection
# ---------------------------------------------------------------------------
