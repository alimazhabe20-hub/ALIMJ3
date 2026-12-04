import os
os.environ.setdefault("BOT_TOKEN", "123:dummy")
os.environ.setdefault("STARTUP_CHECK", "false")

from bot.features.shopping.shop_intent_match import (
    _shopping_product_match, _shopping_intent, _valid_product_url,
)
from bot.features.shopping.shop_rank_logic import _rank


def test_natural_leather_is_a_hard_requirement():
    query = "کمربند چرم طبیعی زیر یک میلیون"
    intent = _shopping_intent(query)
    assert _shopping_product_match({"title": "کمربند مردانه چرم طبیعی گاوی"}, query, intent)
    assert not _shopping_product_match({"title": "کمربند مردانه چرم مصنوعی"}, query, intent)
    assert not _shopping_product_match({"title": "کمربند چرمی"}, query, intent)


def test_product_urls_must_be_real_product_routes():
    assert _valid_product_url("https://www.digikala.com/product/dkp-123/", "دیجی‌کالا")
    assert not _valid_product_url("https://www.digikala.com/search/?q=belt", "دیجی‌کالا")
    assert _valid_product_url("https://torob.com/p/5778626a-7bef-4da8-9d59-7a99725e9f7b/", "ترب")
    assert not _valid_product_url("https://torob.com/search/?query=belt", "ترب")
    assert not _valid_product_url("http://torob.com/p/abc/", "ترب")


def test_digikala_precedes_torob_after_eligibility_filter():
    query = "کمربند چرم طبیعی"
    rows = [
        {"title": "کمربند چرم طبیعی گاوی", "url": "https://torob.com/p/abc-def/", "price": 180000, "source": "ترب", "_verified_direct": True},
        {"title": "کمربند چرم طبیعی گاوی", "url": "https://www.digikala.com/product/dkp-123/", "price": 220000, "source": "دیجی‌کالا", "_verified_direct": True},
        {"title": "کمربند چرم مصنوعی", "url": "https://torob.com/p/abc-ghi/", "price": 100000, "source": "ترب", "_verified_direct": True},
    ]
    ranked = _rank(rows, query, 1000000)
    assert [r["source"] for r in ranked] == ["دیجی‌کالا", "ترب"]
