"""Iran/foreign shopping source maps and trust scores."""
from __future__ import annotations

IRAN_SITES = {
    "torob.com": "ترب",
    "digikala.com": "دیجی‌کالا",
    "shopino.app": "شاپینو",
    "technolife.ir": "تکنولایف",
    "snappshop.ir": "اسنپ‌شاپ",
    "emalls.ir": "ایمالز",
    "mobile.ir": "موبایل.ir",
    "basalam.com": "باسلام",
    "digistyle.com": "دیجی‌استایل",
    "modiseh.com": "مدیسه",
    "meghdadit.com": "مقداد آی‌تی",
    "kalaoma.com": "کالاوما",
    "19kala.com": "۱۹کالا",
}

FOREIGN_ALIASES = {
    "amazon": "amazon.com",
    "آمازون": "amazon.com",
    "ebay": "ebay.com",
    "ایبی": "ebay.com",
    "aliexpress": "aliexpress.com",
    "علی اکسپرس": "aliexpress.com",
    "علی‌اکسپرس": "aliexpress.com",
    "walmart": "walmart.com",
    "وال مارت": "walmart.com",
    "bestbuy": "bestbuy.com",
    "best buy": "bestbuy.com",
    "etsy": "etsy.com",
    "اتسی": "etsy.com",
    "newegg": "newegg.com",
    "noon": "noon.com",
    "نون": "noon.com",
    "temu": "temu.com",
    "تیمو": "temu.com",
    "shein": "shein.com",
    "شین": "shein.com",
}

IRAN_ALIASES = {
    "دیجی کالا": "digikala.com",
    "دیجی‌کالا": "digikala.com",
    "دیجیکالا": "digikala.com",
    "دیجی‌کالا": "digikala.com",
    "digikala": "digikala.com",
    "dk": "digikala.com",
    "ترب": "torob.com",
    "torob": "torob.com",
    "شاپینو": "shopino.app",
    "شاپی نو": "shopino.app",
    "shopino": "shopino.app",
    "تکنولایف": "technolife.ir",
    "technolife": "technolife.ir",
    "اسنپ شاپ": "snappshop.ir",
    "اسنپ‌شاپ": "snappshop.ir",
    "snappshop": "snappshop.ir",
    "ایمالز": "emalls.ir",
    "emalls": "emalls.ir",
    "موبایل دات آی آر": "mobile.ir",
    "mobile.ir": "mobile.ir",
    "باسلام": "basalam.com",
    "basalam": "basalam.com",
    "دیجی استایل": "digistyle.com",
    "دیجی‌استایل": "digistyle.com",
}

TRUST = {
    "دیجی‌کالا": 100,
    "ترب": 96,
    "شاپینو": 90,
    "تکنولایف": 94,
    "ایمالز": 92,
    "اسنپ‌شاپ": 91,
    "باسلام": 86,
    "دیجی‌استایل": 88,
    "مدیسه": 85,
    "موبایل.ir": 84,
    "مقداد آی‌تی": 83,
    "کالاوما": 82,
    "۱۹کالا": 81,
    "وب": 60,
}

SOURCES = {
    "digikala": {"label": "دیجی‌کالا", "domains": ["digikala.com"]},
    "torob": {"label": "ترب", "domains": ["torob.com"]},
    "shopino": {"label": "شاپینو", "domains": ["shopino.app"]},
    "snappshop": {"label": "اسنپ‌شاپ", "domains": ["snappshop.ir"]},
    "emalls": {"label": "ایمالز", "domains": ["emalls.ir"]},
    "basalam": {"label": "باسلام", "domains": ["basalam.com"]},
    "technolife": {"label": "تکنولایف", "domains": ["technolife.ir"]},
    "momtaz": {"label": "مقداد آی‌تی", "domains": ["meghdadit.com"]},
    "kalaoma": {"label": "کالاوما", "domains": ["kalaoma.com"]},
    "19kala": {"label": "۱۹کالا", "domains": ["19kala.com"]},
    "mobile": {"label": "موبایل‌دات‌آی‌آر", "domains": ["mobile.ir"]},
    "digistyle": {"label": "دیجی‌استایل", "domains": ["digistyle.com"]},
    "modiseh": {"label": "مدیسه", "domains": ["modiseh.com"]},
    "instagram": {"label": "اینستاگرام", "domains": ["instagram.com"]},
    "general": {"label": "وب / سایر", "domains": []},
}

_SOURCE_SEARCH_URLS = {
    "shopino.app": "https://shopino.app/search?q={q}",
    "technolife.ir": "https://www.technolife.ir/search?search={q}",
    "snappshop.ir": "https://snappshop.ir/search/{q}",
    "emalls.ir": "https://emalls.ir/Search.aspx?search={q}",
    "meghdadit.com": "https://meghdadit.com/search?q={q}",
    "kalaoma.com": "https://kalaoma.com/search?q={q}",
    "19kala.com": "https://www.19kala.com/search/?q={q}",
    "mobile.ir": "https://www.mobile.ir/phones/search.aspx?search={q}",
}

INSTA_KEYWORDS = [
    "فروشگاه", "شاپ", "خرید", "قیمت", "فروش آنلاین", "online shop",
    "فروشگاه اینترنتی", "خرید آنلاین",
]


__all__ = [
    "IRAN_SITES", "FOREIGN_ALIASES", "IRAN_ALIASES", "TRUST", "SOURCES",
    "_SOURCE_SEARCH_URLS", "INSTA_KEYWORDS",
]
