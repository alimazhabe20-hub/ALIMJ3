"""تشخیص هوشمند نیت — بدون حذف قابلیت‌ها."""
from __future__ import annotations

import re
from typing import Optional, Tuple, Dict, Any

FA_DIGITS_TABLE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_fa(text: str | None) -> str:
    """نرمال‌سازی استاندارد متن فارسی."""
    t = str(text or "").strip()
    if not t:
        return ""
    t = t.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    t = __import__("re").sub(r"\s+", " ", t).strip()
    return t



# پاک کردن حافظه: «پاک کردن حافظه»، «حذف حافظه ربات»، «حافظه رو پاک کن»، «ریست حافظه»، «همه چی رو فراموش کن»
CLEAR_MEMORY_RE = re.compile(
    r"(?:پاک\s*(?:کردن|کن)\s*(?:ی\s*)?حافظه|حذف\s*(?:کردن\s*)?حافظه|ریست\s*حافظه|"
    r"حافظه\s*(?:ات|ت|ی\s*ربات|ربات|گروه)?\s*(?:را|رو|و)?\s*(?:پاک|حذف|ریست)|"
    r"(?:همه\s*چی|همه\s*چیز|همه\s*رو)\s*(?:رو|را)?\s*فراموش\s*کن|clear\s*memory|reset\s*memory)",
    re.I,
)

# روشن/خاموش کردن هوش مصنوعی گروه با متن (فقط ادمین)
TOGGLE_AI_RE = re.compile(r"^\s*(?:ربات\s*)?(خاموش|روشن|غیرفعال|فعال)\s*(?:شو|کن|باش)?\s*[.!؟?]*\s*$", re.I)

# درخواست‌های مبهم که بدون موضوع معنا ندارند
VAGUE_RE = re.compile(r"^\s*(?:تحلیل(?:\s*کن|ش\s*کن|\s*کامل(?:[\u200c\s]*تر)?)?|توضیح(?:\s*بده)?|بررسی\s*کن|نظرت\s*چیه|کامل[\u200c\s]*تر|بیشتر)\s*[.!؟?]*\s*$", re.I)


def _clean(text: str) -> str:
    t = (text or "").strip()
    # نرمال‌سازی نیم‌فاصله برای تطبیق «کامل‌تر» و مشابه
    t = t.replace("‌", " ").replace("‌", " ")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^(?:ربات|هوشمند|!)\s*", "", t, flags=re.I).strip()
    t = re.sub(r"^/(?:ask|ai)(?:@\w+)?\s*", "", t, flags=re.I).strip()
    return t or (text or "").strip()


def detect_intent(text: str, *, has_reply_media: bool = False, is_reply_to_bot: bool = False) -> Tuple[str, str]:
    """
    Returns (intent, cleaned_query)

    intents:
      help, download, price_dollar, price_euro, price_gold, crypto,
      analyze_gold, analyze_crypto, weather, shop, vision, memory,
      summary, clear_memory, followup,
      online_notify, send_to_user, when_speaks, fun_roleplay, personal_info,
      ai
    """
    t = (text or "").strip()
    if not t:
        return "help", ""

    low = t.lower()
    cleaned = _clean(t)

    # قابلیت‌های محدود تلگرام / پیام معلق / فان — قبل از بقیه
    try:
        from bot.handlers.group_parts.capability_replies import detect_capability_intent
        cap, _meta = detect_capability_intent(t)
        if cap:
            return cap, cleaned
    except Exception:
        pass

    # حافظه / خلاصه
    if CLEAR_MEMORY_RE.search(t):
        return "clear_memory", cleaned
    if re.search(r"(?:حافظه\s*گروه|وضعیت\s*حافظه)", t, re.I):
        return "memory", cleaned
    if re.search(
        r"(?:خلاصه|جمع.?بندی).{0,18}(?:مکالمه|گفتگو|گروه)|(?:مکالمه|گفتگو).{0,18}(?:خلاصه|جمع.?بندی)|خلاصه\s*گروه",
        t,
        re.I,
    ):
        return "summary", cleaned

    if cleaned in {"ربات", "هوشمند", "!", "bot", "help", "راهنما"} or re.fullmatch(r"ربات\s*", t):
        return "help", cleaned

    # دانلود
    if re.search(r"https?://|www\.", t, re.I) and re.search(
        r"(instagram|tiktok|facebook|twitter|x\.com|youtube|youtu\.be|vimeo)", t, re.I
    ):
        return "download", cleaned

    # تحلیل بازار قبل از vision
    if re.search(r"تحلیل\s*طلا|طلا\s*را?\s*تحلیل|analyze\s*gold", t, re.I):
        return "analyze_gold", cleaned
    if re.search(
        r"تحلیل\s*(?:بیتکوین|بیت‌کوین|اتریوم|کریپتو|btc|eth)|(?:بیتکوین|btc)\s*را?\s*تحلیل",
        t,
        re.I,
    ):
        return "analyze_crypto", cleaned

    # قیمت‌ها
    if re.search(r"قیمت\s*دلار|دلار\s*چند|نرخ\s*دلار", t, re.I):
        return "price_dollar", cleaned
    if re.search(r"قیمت\s*یورو|یورو\s*چند", t, re.I):
        return "price_euro", cleaned
    if re.search(r"قیمت\s*طلا|طلای\s*۱۸|گرم\s*۱۸|طلا\s*چند", t, re.I):
        return "price_gold", cleaned
    if re.search(r"(بیتکوین|بیت‌کوین|اتریوم|تتر|btc|eth|usdt)", low) and re.search(
        r"قیمت|چند|چقدر|نرخ", t, re.I
    ):
        return "crypto", cleaned

    # هوا — استخراج شهر در fast_path
    if re.search(r"هوا|آب\s*و\s*هوا|دما", t, re.I):
        return "weather", cleaned

    # خرید — نام کالا + فعل/نشانه خرید باید قبل از AI تشخیص داده شود.
    # «کاپشن مردانه میخوام» و «کاپشن زیر سه میلیون می‌خوام» درخواست خرید هستند، نه کپشن‌نویسی.
    shop_product = re.search(
        r"(?:باتری|باطری|شارژر|گوشی|موبایل|تبلت|لپ\s*تاپ|هدفون|هندزفری|"
        r"کفش|کتانی|بوت|نیم\s*بوت|صندل|کاپشن|کاپشن|پالتو|بارانی|"
        r"سویشرت|هودی|ژاکت|لباس|پیراهن|تیشرت|تی\s*شرت|شلوار|جین|"
        r"کت\s*و\s*شلوار|کت|مانتو|کیف|کوله|کیف\s*دستی|ساعت|عینک|"
        r"عطر|ادکلن|لوازم\s*آرایش|هدفون|اسپیکر|دوربین|کنسول|پلی\s*استیشن)",
        t,
        re.I,
    )
    shop_purchase_cue = re.search(
        r"(?:می\s*خوام|می\s*خواهم|می\s*خوامش|می\s*خواهمش|"
        r"قصد\s*خرید|برای\s*خرید|بخرم|بخر|سفارش\s*بده|"
        r"پیدا\s*کن|برام\s*پیدا|برام\s*بخر|دنبال\s*(?:ش|یه|یک)?|"
        r"لینک(?:ش)?\s*(?:بده|بفرست)|قیمت\s*(?:ش|این|اون)?)",
        t,
        re.I,
    )
    if re.search(r"آهنگ|ترانه|موسیقی|lyrics|اپدیت|آپدیت", t, re.I):
        pass  # intentionally not shop
    elif shop_product and shop_purchase_cue:
        return "shop", cleaned
    elif re.search(r"(?:برام\s*بخر|میخوام\s*بخرم|لینک(?:ش)?\s*بفرست)", t, re.I):
        return "shop", cleaned
    elif re.search(r"پیدا\s*کن", t, re.I) and re.search(
        r"(?:باتری|باطری|شارژر|گوشی|ساعت|لپ\s*تاپ|هدفون|کفش|کاپشن|لباس)", t, re.I
    ):
        return "shop", cleaned
    elif re.search(r"(?:باتری|باطری|شارژر|گوشی|ساعت|لپ\s*تاپ)", t, re.I) and re.search(
        r"(?:بخر|قیمت|چند|میخوام|لینک)", t, re.I
    ):
        return "shop", cleaned

    # vision: مدیا در reply یا اشاره صریح به عکس
    if has_reply_media and re.search(
        r"(?:تحلیل|اینو|اینا|ببین|چیه|توضیح|describe|analyze)", t, re.I
    ):
        return "vision", cleaned
    if re.search(
        r"(?:این\s*عکس|این\s*تصویر|عکس\s*رو|تصویر\s*رو|اینو\s*تحلیل|اینا\s*تحلیل|تحلیل\s*عکس)",
        t,
        re.I,
    ):
        return "vision", cleaned

    # سؤال مکان صحنه/عکس/ویدیو — نباید به آب‌وهوا برود
    if re.search(
        r"(?:کجا\s*ست|کجاست|کجا\s*بود|کجا\s*هست|"
        r"کجای\s*(?:دنیا|جهان|ایران)|کدام\s*(?:کشور|شهر|منطقه)|"
        r"(?:این|اون)\s*(?:جا|مکان|لوکیشن|محل)|"
        r"لوکیشن\s*(?:کجاست|چیه)|"
        r"ببین\s*کجا|مکان\s*(?:ش|شو)?\s*(?:بگو|چیه))",
        cleaned,
        re.I,
    ) and not re.search(r"(?:هوا|دما|باران|پیش\s*بینی)", cleaned, re.I):
        return "place_from_media", cleaned

    # follow-up کوتاه وقتی به پیام ربات ریپلای شده
    if is_reply_to_bot and len(cleaned) <= 120:
        if re.search(
            r"(?:بیشتر|ادامه|کامل\s*تر|کاملتر|جزئیات|توضیح|"
            r"تحلیل\s*کامل|تحلیل\s*بیشتر|بیشتر\s*توضیح|"
            r"چرا|چطور|یعنی\s*چی|مثلا|خب|بعدش|دیگه\s*چی|"
            r"همان|همون|دقیق\s*تر|عمیق\s*تر|مفصل\s*تر|"
            r"بیشتر\s*بگو|ادامه\s*بده|بیشتر\s*درباره|"
            r"کجا\s*ست|کجاست|کجا\s*بود|کجا\s*هست|لوکیشن)",
            t,
            re.I,
        ):
            return "followup", cleaned
        # سؤال کوتاه هم followup است
        if cleaned.endswith("؟") or cleaned.endswith("?"):
            return "followup", cleaned
        # دستور کوتاه ادامهٔ تحلیل/پاسخ قبلی
        if re.fullmatch(
            r"\s*(?:تحلیل(?:\s*کامل(?:\s*تر)?)?|کامل(?:\s*تر)?|بیشتر|ادامه|توضیح)\s*[.!؟?]*\s*",
            cleaned,
            re.I,
        ):
            return "followup", cleaned

    return "ai", cleaned


def extract_entities(text: str) -> Dict[str, Any]:
    """استخراج سبک موجودیت‌ها برای مسیرهای ابزار."""
    t = text or ""
    out: Dict[str, Any] = {}
    m = re.search(r"(?:هوای|آب[‌ ]?و[‌ ]?هوای|دمای)\s+([^\s?؟،,]+)", t)
    if m:
        out["city"] = m.group(1).strip()
    m = re.search(r"(?:تا|زیر|حداکثر)\s*([\d۰-۹,،]+)\s*(?:هزار|میلیون)?\s*تومان", t)
    if m:
        out["budget_hint"] = m.group(0)
    if re.search(r"ایفون|iphone|آیفون", t, re.I):
        out["product_family"] = "iphone"
    if re.search(r"باتری|باطری", t, re.I):
        out["product"] = "battery"
    return out


def is_addressed_to_bot(text: str, bot_username: str = "") -> bool:
    t = text or ""
    if re.search(r"(?:^|\s)(?:ربات|هوشمند|دستیار)\b", t, re.I):
        return True
    if bot_username and f"@{bot_username.lower()}" in t.lower():
        return True
    if t.strip().startswith("!") or t.strip().startswith("/ask") or t.strip().startswith("/ai"):
        return True
    return False
