"""UI/UX حرفه‌ای پاسخ‌های گروه — قالب یکدست، امن (HTML-escaped)، دکمه‌ها و کارت‌ها."""
from __future__ import annotations

from urllib.parse import quote
from telegram import InlineKeyboardButton, InlineKeyboardMarkup


# ─── پایه و امنیت HTML ─────────────────────────────────────────────

def hr() -> str:
    return "────────────"


def esc(s: str | None) -> str:
    """فرار دادن کاراکترهای حساس HTML برای جلوگیری از خطای parse در تلگرام."""
    return (
        str(s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def b(s: str | None) -> str:
    return f"<b>{esc(s)}</b>"


def i(s: str | None) -> str:
    return f"<i>{esc(s)}</i>"


def code(s: str | None) -> str:
    return f"<code>{esc(s)}</code>"


def card(title: str, body: str, *, footer: str | None = None) -> str:
    parts: list[str] = []
    if title:
        parts.append(title.strip())
        parts.append(hr())
    if body:
        parts.append(body.strip())
    if footer:
        parts.append(hr())
        parts.append(footer.strip())
    return "\n".join(parts)


def attr_line(user) -> str:
    if not user:
        return ""
    name = (getattr(user, "full_name", None) or getattr(user, "first_name", None) or "کاربر").strip()
    if len(name) > 22:
        name = name[:20] + "…"
    return f"<i>برای {esc(name)}</i>"


# ─── هدر / فوتر AI ────────────────────────────────────────────────

def ai_header(user=None, *, streaming: bool = False) -> str:
    if streaming:
        return "🤖 <b>روز زیبا</b>\n" + hr() + "\n"
    name_bit = ""
    if user is not None:
        name = (getattr(user, "full_name", None) or getattr(user, "first_name", None) or "").strip()
        if name:
            if len(name) > 20:
                name = name[:18] + "…"
            name_bit = f" · {esc(name)}"
    return f"🤖 <b>روز زیبا</b>{name_bit}\n" + hr() + "\n"


def ai_footer() -> str:
    return "\n" + hr() + "\n💬 ریپلای یا منشن = ادامه"


def streaming_placeholder() -> str:
    return "در حال نوشتن…"


# ─── کارت‌های سریع ────────────────────────────────────────────────

def price_card(
    label: str,
    value: str,
    *,
    source: str = "",
    extra: str = "",
    escape_extra: bool = True,
) -> str:
    body = f"<b>{esc(value)}</b>"
    if extra:
        body += f"\n{esc(extra) if escape_extra else extra}"
    if source:
        body += f"\n<i>{esc(source)}</i>"
    return card(f"💵 {esc(label)}", body)


def weather_card(city: str, lines: str) -> str:
    return card(f"🌤️ آب‌وهوا · {esc(city)}", lines)


def shop_card(body: str) -> str:
    return card("🛒 نتایج خرید", body)


def shop_searching(query: str = "", *, stage: int = 0) -> str:
    """پیام زنده هنگام جستجوی فروشگاهی در گروه."""
    q = esc((query or "").strip()[:40] or "محصول")
    stages = (
        "در حال جستجو در دیجی‌کالا و ترب…",
        "دارم قیمت‌های زنده را جمع می‌کنم…",
        "تقریباً آماده‌ست، دارم مقایسه می‌کنم…",
    )
    line = stages[max(0, min(stage, len(stages) - 1))]
    body = (
        f"🔍 برای «{q}»\n"
        f"{line}\n\n"
        "<i>چند لحظه صبر کن…</i>"
    )
    return card("🛒 خرید", body)


def _sanitize_shop_query(query: str, max_len: int = 60) -> str:
    """پاک‌سازی کوئری برای جلوگیری از تزریق پرامپت یا متن طولانی به URL."""
    q = (query or "").strip()
    for bad in (
        "دستیار:", "کاربر:", "زمینه گروه", "متن پیاده", "متن پیاده‌شده",
        "digikala.com", "torob.com", "\n",
    ):
        if bad in q:
            q = q.split(bad)[0].strip()
    q = " ".join(q.split())[:max_len]
    return q if len(q) >= 2 else "محصول"


def shop_links(query: str) -> str:
    clean_q = _sanitize_shop_query(query, max_len=80)
    q = quote(clean_q)
    label = esc(clean_q[:50] or "جستجو")
    body = (
        f"برای «{label}»\n\n"
        f"🛍 <a href=\"https://www.digikala.com/search/?q={q}\">دیجی‌کالا</a>"
        f"  ·  "
        f"🔎 <a href=\"https://torob.com/search/?query={q}\">ترب</a>\n\n"
        "<i>برای قیمت لحظه‌ای روی لینک بزن</i>"
    )
    return card("🛒 خرید", body)


def shop_fallback(query: str = "", *, reason: str = "") -> str:
    """وقتی جستجوی زنده نتیجه‌ی قابل‌اعتماد داخل بودجه پیدا نکند."""
    clean_q = _sanitize_shop_query(query, max_len=60)
    label = esc(clean_q[:40] or "محصول")
    reason_bit = f"\n{esc(reason)}" if reason else ""
    body = (
        f"برای «{label}» نتیجهٔ قابل‌اعتماد و داخل بودجه "
        f"از منابع زنده پیدا نشد.{reason_bit}\n\n"
        "قیمت حدسی ارائه نمی‌کنم.\n\n"
        f"🛍 <a href=\"https://www.digikala.com/search/?q={quote(clean_q)}\">دیجی‌کالا</a>"
        f"  ·  "
        f"🔎 <a href=\"https://torob.com/search/?query={quote(clean_q)}\">ترب</a>"
    )
    return card("🛒 خرید", body)


def analyze_card(title: str, body: str) -> str:
    return card(f"📊 {esc(title)}", body)


def help_card() -> str:
    body = (
        "<b>سریع</b>\n"
        "💵 قیمت دلار · طلا · بیتکوین\n"
        "🌤️ هوای تهران\n"
        "🛒 باتری ایفون پیدا کن\n"
        "📊 تحلیل طلا\n\n"
        "<b>هوشمند</b>\n"
        "عکس + کپشن: ربات اینو تحلیل کن\n"
        "لینک تیک‌تاک/اینستا → دانلود\n"
        "/ask سؤال آزاد\n\n"
        "🧠 حافظه گروه · خلاصه گروه\n\n"
        "<i>ادمین: /groupsettings</i>"
    )
    return card("👋 روز زیبا اینجاست", body)


def group_help_text() -> str:
    """متن راهنمای گروه (سازگار با ایمپورت‌های قدیمی)."""
    return help_card()


def error_card(text: str = "الان نتونستم کامل جواب بدم. دوباره بپرس.") -> str:
    return card("⚠️", esc(text))


# ─── کیبوردها ──────────────────────────────────────────────────────

def kb_ai(user_id: int = 0, answer_id: str | None = None) -> InlineKeyboardMarkup:
    aid = (str(answer_id).strip() if answer_id else "") or "last"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("➕ ادامه", callback_data=f"ai_continue:{aid}"),
                InlineKeyboardButton("👍", callback_data=f"gfb:up:{user_id}"),
                InlineKeyboardButton("👎", callback_data=f"gfb:dn:{user_id}"),
            ],
            [InlineKeyboardButton("بستن", callback_data="group_dismiss")],
        ]
    )


def continue_keyboard(user_id: int = 0, answer_id: str | None = None) -> InlineKeyboardMarkup:
    """کیبورد ادامه (سازگار با ایمپورت‌های قدیمی)."""
    return kb_ai(user_id, answer_id=answer_id)


def kb_price() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔄 دلار", callback_data="gquick:dollar"),
                InlineKeyboardButton("🥇 طلا", callback_data="gquick:gold"),
                InlineKeyboardButton("₿ BTC", callback_data="gquick:btc"),
            ]
        ]
    )


def kb_shop(query: str) -> InlineKeyboardMarkup:
    q = quote(_sanitize_shop_query(query, max_len=60))
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("دیجی‌کالا", url=f"https://www.digikala.com/search/?q={q}"),
                InlineKeyboardButton("ترب", url=f"https://torob.com/search/?query={q}"),
            ]
        ]
    )


def kb_help() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("💵 دلار", callback_data="gquick:dollar"),
                InlineKeyboardButton("🌤️ هوا", callback_data="gquick:weather"),
            ],
            [
                InlineKeyboardButton("🥇 طلا", callback_data="gquick:gold"),
                InlineKeyboardButton("₿ BTC", callback_data="gquick:btc"),
            ],
        ]
    )


def kb_dismiss() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("بستن", callback_data="group_dismiss")]])


def memory_card(stats: dict | None = None, preview: str = "") -> str:
    stats = stats or {}
    turns = int(stats.get("turns", 0) or 0)
    body = f"نوبت‌های ذخیره‌شده: <b>{turns}</b>"
    if preview:
        body += "\n\n<b>آخرین زمینه</b>\n" + esc(preview[:700])
    body += "\n\n<code>خلاصه گروه</code> · <code>پاک کردن حافظه</code>"
    return card("🧠 حافظه گروه", body)


def summary_card(summary: str) -> str:
    return card("📚 خلاصه گروه", esc((summary or "خالی")[:3500]))


def kb_memory() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📚 خلاصه", callback_data="gmem:summary"),
                InlineKeyboardButton("🗑 پاک کردن", callback_data="gmem:clear"),
            ],
            [InlineKeyboardButton("بستن", callback_data="group_dismiss")],
        ]
    )
