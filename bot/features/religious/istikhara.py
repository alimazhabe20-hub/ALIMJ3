"""استخاره بر اساس صفحات قرآن عثمان‌طه (جدول معتبر)"""
import random
import hashlib
from datetime import datetime
import pytz
from bot.config import config
from bot.features.religious.istikhara_data import PAGE_DETAIL

tehran_tz = pytz.timezone(config.TIMEZONE)

# نتیجه کوتاه هر صفحه (صفحات فرد ۱ تا ۶۰۳)
from bot.features.religious.istikhara_data import PAGE_RESULT




def _emoji(res: str) -> str:
    r = res.replace(" ", "")
    if "بسیاربسیارخوب" in r or "بسیار بسیار خوب" in res:
        return "✅✅"
    if "بسیارخوب" in r or "بسیار خوب" in res:
        return "✅"
    if "خوب" in res and "بد" not in res and "میانه" not in res:
        return "🟢"
    if "میانه خوب" in res or "میانه رو به خوب" in res:
        return "🟡🟢"
    if "میانه بد" in res or "میانه رو به بد" in res:
        return "🟡🔴"
    if "میانه" in res:
        return "🟡"
    if "بسیاربسیاربد" in r or "بسیار بسیار بد" in res:
        return "❌❌"
    if "بسیاربد" in r or "بسیار بد" in res:
        return "❌"
    if "بد" in res:
        return "🔴"
    return "🔵"


def istikhara_intro() -> str:
    return (
        "🙏 **آماده‌سازی برای استخاره**\n\n"
        "قبل از گرفتن استخاره لطفاً این کارها را انجام دهید:\n\n"
        "1️⃣ **سه بار سوره توحید** بخوانید:\n"
        "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ\n"
        "قُلْ هُوَ اللَّهُ أَحَدٌ ۝ اللَّهُ الصَّمَدُ ۝\n"
        "لَمْ يَلِدْ وَلَمْ يُولَدْ ۝ وَلَمْ يَكُن لَّهُ كُفُوًا أَحَدٌ\n\n"
        "2️⃣ **سه بار صلوات** بفرستید:\n"
        "اللَّهُمَّ صَلِّ عَلَى مُحَمَّدٍ وَ آلِ مُحَمَّدٍ\n\n"
        "3️⃣ **دعای استخاره** را بخوانید:\n"
        "اللَّهُمَّ إِنِّي أَسْتَخِيرُكَ بِعِلْمِكَ وَأَسْتَقْدِرُكَ بِقُدْرَتِكَ\n"
        "وَأَسْأَلُكَ مِن فَضْلِكَ الْعَظِيمِ فَإِنَّكَ تَقْدِرُ وَلَا أَقْدِرُ\n"
        "وَتَعْلَمُ وَلَا أَعْلَمُ وَأَنتَ عَلَّامُ الْغُيُوبِ\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "بعد از خواندن، روی دکمه **«استخاره بگیر»** بزنید.\n"
        "📖 استخاره بر اساس **قرآن عثمان‌طه** (شماره صفحه) انجام می‌شود."
    )


def _format_istikhara_answer(page: int, result: str, detail: str = "") -> str:
    """قالب زیبای جواب و تفسیر استخاره (HTML)."""
    em = _emoji(result)
    lines = [
        "🙏 <b>جواب استخاره</b>",
        "━━━━━━━━━━━━━━",
        f"📖 قرآن عثمان‌طه · صفحه <b>{page}</b>",
        "",
        f"نتیجه: <b>{result}</b> {em}",
    ]
    if detail:
        lines += ["", "📜 <b>تفسیر:</b>", detail.strip()]
    lines += [
        "",
        "━━━━━━━━━━━━━━",
        "🔮 با نیت پاک به خدا توکل کنید.",
        "<i>استخاره راهنماست؛ تصمیم نهایی با خودتان و مشورت است.</i>",
    ]
    return "\n".join(lines)


def istikhara_by_page(page: int | str) -> str:
    """جواب و تفسیر استخاره برای شماره صفحه مشخص (عثمان‌طه)."""
    raw = str(page or "").strip()
    # ارقام فارسی/عربی → انگلیسی
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    raw = raw.translate(trans)
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return (
            "⚠️ شماره صفحه را درست وارد کنید.\n"
            "مثال: <b>129</b> یا <b>۱۲۹</b>\n"
            "صفحات قرآن عثمان‌طه معمولاً فرد هستند (۱ تا ۶۰۳)."
        )
    try:
        p = int(digits)
    except Exception:
        return "⚠️ شماره صفحه نامعتبر است."

    if p < 1 or p > 604:
        return "⚠️ شماره صفحه باید بین <b>۱</b> تا <b>۶۰۴</b> باشد."

    # جدول نتایج روی صفحات فرد است؛ اگر زوج بود نزدیک‌ترین فرد پایین‌تر
    lookup = p if p in PAGE_RESULT else (p - 1 if (p - 1) in PAGE_RESULT else p + 1)
    if lookup not in PAGE_RESULT:
        # نزدیک‌ترین صفحه موجود
        pages = sorted(PAGE_RESULT.keys())
        lookup = min(pages, key=lambda x: abs(x - p))

    result = PAGE_RESULT.get(lookup, "میانه")
    detail = PAGE_DETAIL.get(lookup, "")
    note = ""
    if lookup != p:
        note = f"\n\n<i>صفحه {p} در جدول نبود؛ تفسیر صفحه {lookup} نمایش داده شد.</i>"
    return _format_istikhara_answer(lookup, result, detail) + note


def istikhara_page_prompt() -> str:
    return (
        "📖 <b>جواب استخاره با شماره صفحه</b>\n"
        "━━━━━━━━━━━━━━\n"
        "شماره صفحه‌ای که در قرآن عثمان‌طه باز شده را بفرستید.\n\n"
        "مثال: <code>129</code> یا <code>۱۲۹</code>\n\n"
        "<i>فقط عدد صفحه کافی است.</i>"
    )


async def istikhara(user_id: int = 0) -> str:
    """استخاره واقعی بر اساس جدول صفحات عثمان‌طه"""
    day = datetime.now(tehran_tz).strftime("%Y%m%d%H%M%S")
    seed = int(hashlib.md5(f"{user_id}{day}uthman".encode()).hexdigest(), 16)
    pages = sorted(PAGE_RESULT.keys())
    page = pages[seed % len(pages)]
    result = PAGE_RESULT.get(page, "میانه")
    detail = PAGE_DETAIL.get(page, "")
    return _format_istikhara_answer(page, result, detail)
