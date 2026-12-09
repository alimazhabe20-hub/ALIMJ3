"""Shopping providers registry."""
from bot.features.shopping.providers.digikala import (
    _direct_digikala,
    _digikala_html_fallback,
    _digikala_product_url,
)
from bot.features.shopping.providers.torob import _direct_torob
from bot.features.shopping.providers.shopino import _direct_shopino
from bot.features.shopping.providers.technolife import _direct_technolife
from bot.features.shopping.providers.snappshop import _direct_snappshop
from bot.features.shopping.providers.emalls import _direct_emalls
from bot.features.shopping.providers.basalam import _direct_basalam

__all__ = [
    "_direct_digikala",
    "_digikala_html_fallback",
    "_digikala_product_url",
    "_direct_torob",
    "_direct_shopino",
    "_direct_technolife",
    "_direct_snappshop",
    "_direct_emalls",
    "_direct_basalam",
]
