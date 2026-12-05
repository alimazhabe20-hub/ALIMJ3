"""
Fast-path گروهی: جواب سریع بدون LLM برای موضوعات مشخص.
قیمت ارز/طلا/کریپتو، آب‌وهوا، اوقات شرعی ساده.
"""
from __future__ import annotations

import re
import time
from typing import Optional, Tuple

from bot.logger import logger

# کش ساده حافظه‌ای
_CACHE: dict[str, tuple[float, str]] = {}
_TTL = 45.0  # ثانیه

# آخرین شهر آب‌وهوا برای هر چت (follow-up مثل «چند روز دیگه»)
_LAST_WEATHER_CITY: dict[int, str] = {}
_LAST_WEATHER_TS: dict[int, float] = {}
_LAST_WEATHER_TTL = 3600.0  # ۱ ساعت

_KNOWN_CITIES = (
    "تهران", "مشهد", "اصفهان", "شیراز", "تبریز", "قم", "کرج", "اهواز",
    "کرمانشاه", "ارومیه", "رشت", "کرمان", "یزد", "همدان", "اردبیل",
    "زاهدان", "بندرعباس", "ساری", "قزوین", "خرم‌آباد", "خرم آباد", "سنندج",
    "بوشهر", "اراک", "زنجان", "گرگان", "سمنان", "بجنورد", "ایلام",
    "یاسوج", "بیرجند", "ساوه", "کیش", "قشم", "چابهار",
)

_WEATHER_FOLLOW_RE = re.compile(
    r"(?:"
    r"چند\s*روز(?:\s*دیگه|\s*دیگر|\s*آینده)?"
    r"|فردا|پس\s*فردا|پسفردا"
    r"|هفته\s*(?:آینده|بعد|بعدی|جاری)"
    r"|تا\s*آخر\s*هفته|تا\s*اخر\s*هفته|تا\s*پایان\s*هفته"
    r"|آخر\s*هفته|اخر\s*هفته|پایان\s*هفته"
    r"|این\s*هفته|طی\s*(?:چند\s*)?روز\s*(?:آینده|بعد)?"
    r"|پیش\s*بینی\s*(?:چند\s*روزه|هفتگی|هفته|هوا)?"
    r"|هوای\s*(?:فردا|چند\s*روز|هفته)"
    r"|وضعیت\s*هوا\s*(?:فردا|چند\s*روز|هفته)"
    r")",
    re.I,
)


def _cache_get(key: str) -> Optional[str]:
    item = _CACHE.get(key)
    if not item:
        return None
    ts, val = item
    if time.time() - ts > _TTL:
        return None
    return val


def _cache_set(key: str, val: str) -> None:
    _CACHE[key] = (time.time(), val)


def _fmt_toman(rial_or_toman: int, *, already_toman: bool = False) -> str:
    v = int(rial_or_toman)
    # tgju معمولاً ریال می‌دهد؛ نمایش تومان
    if not already_toman and v > 100_000:
        v = v // 10
    return f"{v:,}"


_CRYPTO_MAP = {
    "بیتکوین": "btc",
    "بیت‌کوین": "btc",
    "بیت کوین": "btc",
    "btc": "btc",
    "bitcoin": "btc",
    "اتریوم": "eth",
    "eth": "eth",
    "ethereum": "eth",
    "تتر": "usdt",
    "usdt": "usdt",
    "sol": "sol",
    "سولانا": "sol",
}


_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _to_float_fa(raw: str) -> float | None:
    s = str(raw or "").strip().translate(_FA_DIGITS).replace(",", ".").replace("٫", ".")
    try:
        v = float(s)
        return v if v > 0 else None
    except Exception:
        return None


def _parse_gold_grams(text: str) -> float | None:
    """استخراج وزن طلا به گرم از متن‌هایی مثل 0.15 طلا / ۲ گرم طلا / نیم گرم."""
    if not text:
        return None
    t = str(text).strip().translate(_FA_DIGITS)
    t = t.replace("ي", "ی").replace("ك", "ک")
    # حذف خطاب به ربات
    t = re.sub(r"^(?:ربات|هوشمند|!)\s*", "", t, flags=re.I).strip()

    word_map = {
        "نیم": 0.5, "نصف": 0.5, "نصفه": 0.5,
        "ربع": 0.25, "یک": 1.0, "یه": 1.0, "دو": 2.0, "سه": 3.0,
        "چهار": 4.0, "پنج": 5.0, "شش": 6.0, "شیش": 6.0,
        "هفت": 7.0, "هشت": 8.0, "نه": 9.0, "ده": 10.0,
    }

    # 0.15 طلا / 0.15 گرم طلا / ۲ گرم طلا
    m = re.search(
        r"(?:^|\s)(\d+(?:[./]\d+)?)\s*(?:گرم(?:ی)?\s*)?(?:طلا|گلد|gold)\b",
        t,
        re.I,
    )
    if m:
        return _to_float_fa(m.group(1))

    # طلا 0.15 / طلای 2 گرم
    m = re.search(
        r"(?:طلا|گلد|gold)\s*(?:ی|یِ)?\s*(\d+(?:[./]\d+)?)\s*(?:گرم)?",
        t,
        re.I,
    )
    if m:
        return _to_float_fa(m.group(1))

    # نیم گرم طلا / دو گرم طلا
    m = re.search(
        r"(نیم|نصف|نصفه|ربع|یک|یه|دو|سه|چهار|پنج|شش|شیش|هفت|هشت|نه|ده)"
        r"\s*(?:گرم(?:ی)?)?\s*(?:طلا|گلد|gold)\b",
        t,
        re.I,
    )
    if m:
        return float(word_map.get(m.group(1), 0) or 0) or None

    # فقط عدد اعشاری کوچک + طلا در متن کوتاه (مثل «0.15 طلا»)
    if re.search(r"طلا|گلد|gold", t, re.I) and len(t) <= 40:
        m = re.search(r"(\d+[./]\d+|\d+)", t)
        if m:
            v = _to_float_fa(m.group(1))
            # وزن معقول برای جواهرات/سکه کوچک
            if v is not None and 0.01 <= v <= 500:
                return v
    return None


def detect_fast_intent(text: str) -> Optional[str]:
    """برگرداندن نوع fast-path یا None."""
    if not text:
        return None
    t = text.strip()
    low = t.lower()

    # دلار / یورو
    if re.search(r"قیمت\s*دلار|دلار\s*چند|نرخ\s*دلار|dollar", t, re.I):
        return "dollar"
    if re.search(r"قیمت\s*یورو|یورو\s*چند|نرخ\s*یورو", t, re.I):
        return "euro"
    # تحلیل بازار
    if re.search(r"تحلیل\s*طلا|طلا\s*را?\s*تحلیل", t, re.I):
        return "analyze_gold"
    if re.search(r"تحلیل\s*(?:بیتکوین|بیت‌کوین|اتریوم|btc|eth)|(?:بیتکوین|btc)\s*را?\s*تحلیل", t, re.I):
        return "analyze_crypto"
    # ماشین‌حساب وزن طلا: 0.15 طلا / ۲ گرم طلا / نیم گرم طلا
    if _parse_gold_grams(t) is not None:
        return "gold_grams"
    # طلا (قیمت هر گرم)
    if re.search(r"قیمت\s*طلا|طلای\s*۱۸|گرم\s*۱۸|طلا\s*چند", t, re.I):
        return "gold"
    # کریپتو ساده
    for fa, sym in _CRYPTO_MAP.items():
        if fa in low or fa in t:
            if re.search(r"قیمت|چند|چقدر|نرخ", t, re.I) or len(t) <= 24:
                return f"crypto:{sym}"
    # هوا / پیش‌بینی
    if re.search(r"هوا|آب\s*و\s*هوا|دما|باران|پیش\s*بینی", t, re.I):
        # «پیش‌بینی» یا بازه زمانی → چندروزه
        if _WEATHER_FOLLOW_RE.search(t) or re.search(r"پیش\s*بینی", t, re.I):
            return "weather_forecast"
        return "weather"
    # follow-up زمانی خالص (چند روز دیگه / فردا) فقط اگر اخیراً هوا پرسیده شده
    if _WEATHER_FOLLOW_RE.search(t) and not re.search(
        r"(?:قیمت|دلار|طلا|خرید|گوشی|ساعت|جلسه|میونگ|قرار)", t, re.I
    ):
        # بدون chat_id در detect؛ در run_fast_path با context/chat_id کامل می‌شود
        return "weather_forecast_maybe"
    # خرید: نام کالا همراه با «می‌خوام/می‌خواهم» یا سقف بودجه، درخواست فروشگاهی است.
    # این تشخیص مستقل از فعل «پیدا کن» است تا جمله محاوره‌ای «کاپشن مردانه میخوام» هم کار کند.
    shop_product = re.search(
        r"(?:باتری|باطری|شارژر|گوشی|موبایل|تبلت|لپ\s*تاپ|هدفون|هندزفری|"
        r"کفش|کتانی|بوت|نیم\s*بوت|صندل|کاپشن|پالتو|بارانی|سویشرت|هودی|ژاکت|"
        r"لباس|پیراهن|تیشرت|تی\s*شرت|شلوار|جین|کت|مانتو|کیف|کوله|ساعت|عینک|"
        r"عطر|ادکلن|اسپیکر|دوربین|کنسول|پلی\s*استیشن)",
        t,
        re.I,
    )
    shop_cue = re.search(
        r"(?:می\s*خوام|می\s*خواهم|می\s*خوامش|می\s*خواهمش|"
        r"قصد\s*خرید|برای\s*خرید|بخرم|بخر|سفارش\s*بده|"
        r"پیدا\s*کن|برام\s*پیدا|برام\s*بخر|دنبال|بگرد|جستجو|سرچ|"
        r"لینک\s*(?:بده|بفرست)|زیر\s*[0-9۰-۹]|تا\s*[0-9۰-۹])",
        t,
        re.I,
    )
    if shop_product and shop_cue:
        return "shop"
    # خرید صریح عمومی (سازگاری با فرمان‌های قدیمی)
    if re.search(r"(?:پیدا\s*کن|برام\s*بخر|میخوام\s*بخرم|لینک\s*بده)", t, re.I):
        return "shop"
    if re.search(r"(?:باتری|باطری|شارژر|گوشی)", t, re.I) and re.search(r"(?:پیدا|بخر|قیمت|چند|میخوام)", t, re.I):
        return "shop"
    # دنبال + کالا/بودجه/فروشگاه
    if re.search(r"(?:دنبال|بگرد|جستجو|سرچ)", t, re.I) and re.search(
        r"(?:عطر|ادکلن|گوشی|لپ\s*تاپ|کفش|لباس|کاپشن|پالتو|هودی|شلوار|زیر\s*\d+|تا\s*\d+|شاپینو|shopino|دیجی|ترب)",
        t,
        re.I,
    ):
        return "shop"
    if re.search(r"شاپینو|shopino", t, re.I) and re.search(
        r"(?:عطر|ادکلن|قیمت|زیر|تا|بخر|پیدا|دنبال)", t, re.I
    ):
        return "shop"
    return None


def _remember_weather_city(chat_id: int | None, city: str) -> None:
    if chat_id is None or not city:
        return
    _LAST_WEATHER_CITY[int(chat_id)] = city
    _LAST_WEATHER_TS[int(chat_id)] = time.time()


def _last_weather_city(chat_id: int | None) -> str | None:
    if chat_id is None:
        return None
    cid = int(chat_id)
    ts = _LAST_WEATHER_TS.get(cid, 0)
    if time.time() - ts > _LAST_WEATHER_TTL:
        return None
    return _LAST_WEATHER_CITY.get(cid)


def _extract_city(text: str, *, fallback: str | None = None, chat_id: int | None = None) -> str:
    t = (text or "").strip()
    # کارت قبلی ربات: آب‌وهوا · قم
    m = re.search(r"آب[‌\s]*و[‌\s]*هوا\s*[·•\-|:]+\s*([^\s\n<]+)", t)
    if m:
        c = m.group(1).strip().strip(chr(0xab)+chr(0xbb)+chr(34)+chr(39))
        if c:
            return c
    # هوای قم / پیش‌بینی هوای قم / دمای قم
    m = re.search(
        r"(?:پیش\s*بینی\s*)?(?:هوای|آب[‌ ]?و[‌ ]?هوای|دمای)\s+([^\s?؟·•,،]+)",
        t,
    )
    if m:
        c = m.group(1).strip().strip(chr(0xab)+chr(0xbb)+chr(34)+chr(39))
        if c and c not in {"فردا", "امروز", "پسفردا", "چند", "هفته"}:
            return c
    # نام شهر شناخته‌شده در متن
    for city in _KNOWN_CITIES:
        if city and city in t:
            return city
    # آخرین شهر همین چت
    prev = _last_weather_city(chat_id)
    if prev:
        return prev
    if fallback:
        return fallback
    return "تهران"



def _format_weather(city: str, w) -> str:
    """تبدیل خروجی get_weather (dict یا str) به متن خوانا."""
    if w is None:
        return ""
    if isinstance(w, str):
        s = w.strip()
        if s.startswith("{") and "temp" in s:
            # احتمالاً str(dict)
            try:
                import ast
                w = ast.literal_eval(s)
            except Exception:
                return s
        else:
            return s
    if not isinstance(w, dict):
        return str(w)

    def g(*keys, default="—"):
        for k in keys:
            if k in w and w[k] is not None and str(w[k]).strip() != "":
                return w[k]
        return default

    temp = g("temp", "temperature", "temperature_2m")
    feels = g("feels_like", "apparent_temperature", default=None)
    cond = g("condition", "desc", "description", "weather")
    humidity = g("humidity", "relative_humidity_2m")
    wind = g("wind", "wind_speed", "wind_speed_10m")
    pressure = g("pressure", "surface_pressure")
    high = g("high", "temp_max", default=None)
    low = g("low", "temp_min", default=None)
    source = g("source", default="")

    lines = [f"🌤️ <b>آب‌وهوا · {city}</b>", "━━━━━━━━━━━━━━"]
    lines.append(f"🌡️ دما: <b>{temp}</b>°C")
    if feels is not None:
        lines.append(f"🤚 حس واقعی: {feels}°C")
    lines.append(f"☁️ وضعیت: {cond}")
    lines.append(f"💧 رطوبت: {humidity}%")
    lines.append(f"💨 باد: {wind} m/s")
    if pressure not in ("—", None):
        lines.append(f"🔵 فشار: {pressure} hPa")
    if high is not None or low is not None:
        lines.append(f"⬆️⬇️ بیشینه/کمینه: {high if high is not None else '—'} / {low if low is not None else '—'}°C")
    if source:
        lines.append(f"<i>منبع: {source}</i>")
    return "\n".join(lines)



def _forecast_multi_day(city: str, days: int = 5) -> str | None:
    """پیش‌بینی چندروزه با Open-Meteo."""
    days = max(2, min(int(days or 5), 7))
    city_name = (city or "تهران").strip()
    # مختصات شهرهای رایج
    coords = {
        "تهران": (35.6892, 51.3890), "مشهد": (36.2970, 59.6062), "اصفهان": (32.6546, 51.6680),
        "شیراز": (29.5918, 52.5837), "تبریز": (38.0962, 46.2738), "قم": (34.6416, 50.8746),
        "کرج": (35.8400, 50.9391), "اهواز": (31.3183, 48.6706), "کرمانشاه": (34.3142, 47.0650),
        "ارومیه": (37.5527, 45.0761), "رشت": (37.2808, 49.5832), "کرمان": (30.2832, 57.0788),
        "یزد": (31.8974, 54.3569), "همدان": (34.7983, 48.5146), "اردبیل": (38.2498, 48.2933),
        "زاهدان": (29.4963, 60.8629), "بندرعباس": (27.1832, 56.2666), "ساری": (36.5633, 53.0601),
        "قزوین": (36.2688, 50.0041), "خرم‌آباد": (33.4878, 48.3558), "خرم آباد": (33.4878, 48.3558),
        "سنندج": (35.3219, 46.9862), "بوشهر": (28.9234, 50.8203), "اراک": (34.0917, 49.6892),
        "زنجان": (36.6736, 48.4787), "گرگان": (36.8427, 54.4439), "سمنان": (35.5769, 53.3953),
        "بجنورد": (37.4750, 57.3333), "ایلام": (33.6374, 46.4226), "یاسوج": (30.6682, 51.5880),
        "بیرجند": (32.8663, 59.2211), "ساوه": (35.0213, 50.3566), "کیش": (26.5570, 53.9800),
        "قشم": (26.9581, 56.2719), "چابهار": (25.2919, 60.6430),
    }
    lat, lon = coords.get(city_name, (35.6892, 51.3890))
    # اگر در لیست نبود، از ماژول weather استفاده کن
    if city_name not in coords:
        try:
            from bot.features.weather.features_weather_weather import _coords, _norm_city
            lat, lon = _coords(_norm_city(city_name))
        except Exception:
            pass

    codes_fa = {
        0: "آفتابی ☀️", 1: "عمدتاً صاف 🌤", 2: "نیمه‌ابری ⛅", 3: "ابری ☁️",
        45: "مه 🌫", 48: "مه یخی 🌫", 51: "باران ریز 🌦", 53: "باران متوسط 🌧",
        55: "باران شدید 🌧", 61: "باران 🌧", 63: "باران متوسط 🌧", 65: "باران شدید ⛈",
        71: "برف ❄️", 73: "برف متوسط ❄️", 75: "برف سنگین ❄️", 80: "رگبار 🌦",
        81: "رگبار متوسط 🌧", 82: "رگبار شدید ⛈", 95: "رعدوبرق ⛈", 96: "تگرگ 🌨",
    }
    weekdays = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]

    try:
        import requests
        from datetime import datetime

        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum",
                "timezone": "Asia/Tehran",
                "forecast_days": days,
            },
            headers={"User-Agent": "ALIMJBot/2.0"},
            timeout=12,
        )
        if r.status_code != 200:
            logger.warning("open-meteo status=%s city=%s", r.status_code, city_name)
            return None
        data = r.json() or {}
        daily = data.get("daily") or {}
        dates = daily.get("time") or []
        wcodes = daily.get("weather_code") or []
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        rains = daily.get("precipitation_sum") or []
        if not dates:
            return None

        lines = [f"🌤️ <b>پیش‌بینی {days} روزه · {city_name}</b>", "━━━━━━━━━━━━━━"]
        for i, d in enumerate(dates[:days]):
            try:
                dt = datetime.strptime(d, "%Y-%m-%d")
                day_name = weekdays[dt.weekday()]
            except Exception:
                day_name = d
            try:
                code = int(wcodes[i]) if i < len(wcodes) and wcodes[i] is not None else -1
            except Exception:
                code = -1
            cond = codes_fa.get(code, "نامشخص")
            hi = highs[i] if i < len(highs) else "—"
            lo = lows[i] if i < len(lows) else "—"
            rain = rains[i] if i < len(rains) else None
            extra = f" · بارش {rain}mm" if rain not in (None, 0, 0.0) else ""
            lines.append(f"📅 <b>{day_name}</b> ({d}): {cond} — {hi}°/{lo}°C{extra}")
        lines.append("<i>منبع: open-meteo</i>")
        return "\n".join(lines)
    except Exception as exc:
        logger.warning("multi-day forecast failed city=%s: %s", city_name, exc)
        return None


async def run_fast_path(text: str, chat_id: int | None = None, context_text: str = "") -> Optional[str]:
    """اجرای fast-path؛ در صورت موفقیت متن آماده برمی‌گرداند.

    chat_id: برای حفظ شهر آب‌وهوای قبلی در follow-up
    context_text: متن پیام قبلی ربات (مثلاً کارت هوا) برای بازیابی شهر
    """
    intent = detect_fast_intent(text)
    # follow-up زمانی فقط وقتی زمینه هوا وجود دارد
    if intent == "weather_forecast_maybe":
        has_ctx = bool(
            (context_text and re.search(r"آب[‌\s]*و[‌\s]*هوا|هوای|دمای", context_text))
            or _last_weather_city(chat_id)
        )
        intent = "weather_forecast" if has_ctx else None
    if not intent and context_text and _WEATHER_FOLLOW_RE.search(text or ""):
        if re.search(r"آب[‌\s]*و[‌\s]*هوا|هوای|دمای", context_text):
            intent = "weather_forecast"
    logger.info("fast_path intent=%s text=%r", intent, (text or "")[:60])
    if not intent:
        return None

    cached = _cache_get(intent if not intent.startswith("crypto:") else intent)
    if cached and intent != "weather":
        return cached

    try:
        if intent == "dollar":
            from bot.api.tgju import get_dollar_price
            price = await get_dollar_price()
            if not price:
                return None
            from bot.handlers.group_parts.group_ui import price_card
            msg = price_card("قیمت دلار", _fmt_toman(price) + " تومان", source="TGJU · به‌روز")
            _cache_set("dollar", msg)
            return msg

        if intent == "euro":
            from bot.api.tgju import get_market_prices
            data = await get_market_prices()
            # fallback: try bulk key
            price = None
            if isinstance(data, dict):
                price = data.get("euro") or data.get("price_eur")
            if not price:
                try:
                    from bot.api.tgju import _fetch_bulk, _parse_price
                    bulk = await _fetch_bulk()
                    item = bulk.get("price_eur") or bulk.get("price_euro") or {}
                    price = _parse_price(item.get("p") if isinstance(item, dict) else item)
                except Exception:
                    price = None
            if not price:
                return None
            msg = (
                f"💶 <b>قیمت یورو</b>\n"
                f"━━━━━━━━━━━━━━\n"
                f"نرخ: <b>{_fmt_toman(int(price))}</b> تومان\n"
                f"<i>منبع: TGJU · به‌روز</i>"
            )
            _cache_set("euro", msg)
            return msg

        if intent == "gold":
            from bot.api.tgju import get_gold18_price
            price = await get_gold18_price()
            if not price:
                return None
            msg = (
                f"🥇 <b>طلای ۱۸ عیار</b>\n"
                f"━━━━━━━━━━━━━━\n"
                f"هر گرم: <b>{_fmt_toman(price)}</b> تومان\n"
                f"<i>منبع: TGJU · به‌روز</i>"
            )
            _cache_set("gold", msg)
            return msg

        if intent == "gold_grams":
            grams = _parse_gold_grams(text)
            if not grams:
                return None
            from bot.api.tgju import get_gold18_price, get_dollar_price
            import asyncio
            gold_rial, dollar_rial = await asyncio.gather(
                get_gold18_price(),
                get_dollar_price(),
                return_exceptions=True,
            )
            if isinstance(gold_rial, Exception) or not gold_rial:
                return None
            # TGJU معمولاً ریال می‌دهد؛ نمایش تومان
            gold_toman = int(gold_rial) // 10 if int(gold_rial) > 100_000 else int(gold_rial)
            pure_toman = int(round(grams * gold_toman))
            # حداقل خرید بدون اجرت با مالیات ارزش‌افزوده ~۹٪
            with_tax_toman = int(round(pure_toman * 1.09))

            dollar_line = ""
            tax_dollar_line = ""
            if not isinstance(dollar_rial, Exception) and dollar_rial:
                dollar_toman = int(dollar_rial) // 10 if int(dollar_rial) > 100_000 else int(dollar_rial)
                if dollar_toman > 0:
                    pure_usd = pure_toman / dollar_toman
                    tax_usd = with_tax_toman / dollar_toman
                    dollar_line = f"💵 <b>{pure_usd:,.2f}$</b>\n"
                    tax_dollar_line = f"💵 <b>{tax_usd:,.2f}$</b>\n"

            grams_txt = f"{grams:g}" if grams != int(grams) else str(int(grams))
            from datetime import datetime
            try:
                from zoneinfo import ZoneInfo
                now = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y/%m/%d | %H:%M:%S")
            except Exception:
                now = datetime.now().strftime("%Y/%m/%d | %H:%M:%S")

            msg = (
                f"💰 <b>{grams_txt} گرم طلای ۱۸:</b>\n"
                f"{dollar_line}"
                f"💶 <b>{pure_toman:,}</b> تومان\n\n"
                f"💰 <b>حداقل خرید بدون اجرت (با مالیات ۹٪):</b>\n"
                f"{tax_dollar_line}"
                f"💶 <b>{with_tax_toman:,}</b> تومان\n\n"
                f"🕒 {now}\n\n"
                f"<i>نرخ هر گرم: {_fmt_toman(gold_toman)} تومان · منبع: TGJU</i>\n"
                f"<i>نرخ بازار ممکن است با تأخیر به‌روز شود.</i>"
            )
            _cache_set(f"gold_grams:{grams_txt}", msg)
            return msg

        if intent.startswith("crypto:"):
            sym = intent.split(":", 1)[1]
            from bot.features.market.finance import get_crypto_price
            result = await get_crypto_price(sym)
            if not result or "خطا" in str(result) or "یافت" in str(result):
                return None
            # result ممکن است متن آماده باشد
            msg = f"🪙 <b>{sym.upper()}</b>\n━━━━━━━━━━━━━━\n{result}"
            _cache_set(intent, msg)
            return msg




        if intent == "analyze_gold":
            try:
                from bot.features.market.finance import analyze_gold
                import asyncio
                if asyncio.iscoroutinefunction(analyze_gold):
                    report = await asyncio.wait_for(analyze_gold("1h"), timeout=10.0)
                else:
                    report = await asyncio.wait_for(asyncio.to_thread(analyze_gold, "1h"), timeout=10.0)
                if report:
                    return f"🥇 <b>تحلیل طلا</b>\n━━━━━━━━━━━━━━\n{str(report)[:3500]}"
            except Exception as exc:
                logger.warning("analyze_gold fast_path: %s", exc)
            return None

        if intent == "analyze_crypto":
            try:
                import asyncio, re as _re
                sym = "btc"
                if _re.search(r"اتریوم|eth", text, _re.I):
                    sym = "eth"
                from bot.features.market.finance import analyze_crypto
                if asyncio.iscoroutinefunction(analyze_crypto):
                    report = await asyncio.wait_for(analyze_crypto(sym), timeout=12.0)
                else:
                    report = await asyncio.wait_for(asyncio.to_thread(analyze_crypto, sym), timeout=12.0)
                if report:
                    return f"🪙 <b>تحلیل {sym.upper()}</b>\n━━━━━━━━━━━━━━\n{str(report)[:3500]}"
            except Exception as exc:
                logger.warning("analyze_crypto fast_path: %s", exc)
            return None

        if intent in {"weather", "weather_forecast"}:
            import asyncio
            city = _extract_city(
                (text or "") + "\n" + (context_text or ""),
                chat_id=chat_id,
            )
            try:
                if intent == "weather_forecast" or _WEATHER_FOLLOW_RE.search(text or ""):
                    _days = 7 if re.search(r"هفته|week", text or "", re.I) else 5
                    try:
                        msg = await asyncio.wait_for(
                            asyncio.to_thread(_forecast_multi_day, city, _days),
                            timeout=14.0,
                        )
                    except Exception as fc_exc:
                        logger.warning("forecast path error city=%s: %s", city, fc_exc)
                        msg = None
                    if msg:
                        _remember_weather_city(chat_id, city)
                        _cache_set(f"weather_fc:{city}", msg)
                        return msg
                    # اگر چندروزه fail شد، حداقل هوای فعلی را بده
                try:
                    from bot.api.api_weather import get_weather
                    if asyncio.iscoroutinefunction(get_weather):
                        w = await asyncio.wait_for(get_weather(city), timeout=12.0)
                    else:
                        w = await asyncio.wait_for(asyncio.to_thread(get_weather, city), timeout=12.0)
                    msg = _format_weather(city, w)
                    if msg and "در دسترس نیست" not in msg:
                        _remember_weather_city(chat_id, city)
                        _cache_set(f"weather:{city}", msg)
                        # اگر درخواست پیش‌بینی بود، یک خط توضیح اضافه کن
                        if intent == "weather_forecast":
                            msg = msg + "\n\nℹ️ پیش‌بینی چندروزه الان در دسترس نبود؛ وضعیت فعلی نمایش داده شد."
                        return msg
                    if not msg:
                        return f"⚠️ آب‌وهوای «{city}» الان در دسترس نیست. کمی بعد دوباره امتحان کن."
                    return msg
                except Exception as gw_exc:
                    logger.warning("get_weather failed city=%s: %s", city, gw_exc)
                    return f"⚠️ دریافت آب‌وهوای «{city}» ممکن نشد. کمی بعد دوباره امتحان کن."
            except Exception as exc:
                logger.warning("weather fast_path failed city=%s: %s", city, exc)
                return f"⚠️ دریافت آب‌وهوای «{city}» ممکن نشد. کمی بعد دوباره امتحان کن."

        if intent == "shop":

            import asyncio
            from urllib.parse import quote
            # کوئری تمیز برای جستجو — شبیه پیام اصلی ربات
            raw_text = re.sub(r"^(?:ربات|هوشمند|!)\s*", "", text or "", flags=re.I).strip()
            # بودجه را قبل از پاک‌سازی کوئری استخراج کن تا max_price از دست نرود
            budget_val = 0
            try:
                from bot.features.shopping.shared import _budget as _bdg
                budget_val = int(_bdg(raw_text) or 0)
            except Exception:
                try:
                    from bot.features.market.shopping import _budget as _bdg
                    budget_val = int(_bdg(raw_text) or 0)
                except Exception:
                    budget_val = 0
            q_clean = raw_text
            try:
                from bot.features.shopping.shared import _clean_query as _cq
                q_clean = _cq(q_clean) or q_clean
            except Exception:
                try:
                    from bot.features.market.shopping import _clean_query as _cq
                    q_clean = _cq(q_clean) or q_clean
                except Exception:
                    q_clean = re.sub(
                        r"(?:میخوام|می‌خوام|بخرم|بخر|برام|برای\s*من|"
                        r"لینکش?\s*بفرست|پیدا\s*کن|جستجو\s*کن|خرید)",
                        " ",
                        q_clean,
                        flags=re.I,
                    )
            q_clean = " ".join(q_clean.split()) or (text or "").strip()
            try:
                from bot.features.market import shopping as _sh
                if hasattr(_sh, "_CIRCUIT"):
                    # مدارهای مرده را باز کن تا دوباره شانس داشته باشند
                    _sh._CIRCUIT.clear()
                from bot.features.shopping import shared as _ss
                if hasattr(_ss, "_CIRCUIT"):
                    _ss._CIRCUIT.clear()
            except Exception:
                pass
            result = None
            try:
                from bot.features.market.shopping import search_shopping
                # بودجه را صریح پاس بده (چون از q_clean حذف شده)
                # دیجی‌کالا/ترب از خارج ایران کندند
                kwargs = {"source": "all", "max_results": 8}
                if budget_val > 0:
                    kwargs["max_price"] = budget_val
                result = await asyncio.wait_for(
                    search_shopping(q_clean, **kwargs),
                    timeout=45.0,
                )
            except Exception as exc:
                logger.warning("shop fast_path search failed: %s", exc)
                result = None
            # فقط وقتی نتیجه واقعی و مفید بود جواب بده
            if result and len(str(result)) > 40 and "کامل نبود" not in str(result):
                rs = str(result)
                # نتیجهٔ موفق معمولاً قیمت تومان یا چند آیتم شماره‌دار دارد
                looks_successful = (
                    "تومان" in rs
                    or "**1." in rs
                    or "💰" in rs
                    or "نتایج خرید" in rs
                )
                # فقط پیام‌های واقعاً خالی را رد کن — نه یادداشت‌های فرعی مثل موبونیوز
                bad = (not looks_successful) and (
                    ("نتیجه قابل‌اعتماد از منابع زنده پیدا نشد" in rs)
                    or ("نتیجهٔ قابل‌اعتماد" in rs and "پیدا نشد" in rs)
                    or ("نتیجهٔ زنده و قابل‌اعتماد پیدا نشد" in rs)
                    or (rs.strip().startswith("⚠️") and "پیدا نشد" in rs)
                )
                if not bad:
                    body = rs[:3500]
                    # خروجی موتور خرید Markdown است؛ برای گروه به HTML نزدیک کن
                    body = (
                        body.replace("**", "")
                        .replace("🛒 نتایج خرید چندفروشگاهی", "🛒 نتایج خرید")
                    )
                    try:
                        from bot.handlers.group_parts.group_ui import shop_card
                        return shop_card(body)
                    except Exception:
                        return "🛒 <b>نتایج خرید</b>\n━━━━━━━━━━━━━━\n" + body
            # شکست کنترل‌شده: لینک تمیز HTML (مثل ربات اصلی) نه URL خام encoded
            try:
                from bot.handlers.group_parts.group_ui import shop_fallback
                return shop_fallback(q_clean)
            except Exception:
                q = quote((q_clean or "")[:80])
                return (
                    "🛒 <b>جستجوی خرید</b>\n━━━━━━━━━━━━━━\n"
                    f"برای «{q_clean[:50]}» نتیجه زنده پیدا نشد؛ قیمت حدسی ارائه نمی‌کنم.\n\n"
                    f"🔎 <a href=\"https://torob.com/search/?query={q}\">ترب</a>"
                    f"  ·  "
                    f"🛍 <a href=\"https://www.digikala.com/search/?q={q}\">دیجی‌کالا</a>"
                )


    except Exception as exc:
        logger.warning("fast_path %s failed: %s", intent, exc)
        return None
    return None
