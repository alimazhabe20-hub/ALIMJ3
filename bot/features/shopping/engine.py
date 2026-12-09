"""Shopping engine — public compatibility facade.

Implementation is split across:
  - shared.py   (orchestration + remaining helpers)
  - models.py   (constants + ProductResult)
  - circuit.py  (breaker + retry)
  - cache.py    (memory + Redis)
  - ranking.py  (score, diversify, cross-validate)
  - history.py  (price history)
  - alerts.py   (price alerts)
  - providers/  (digikala, torob, shopino, technolife, snappshop)
"""
from bot.features.shopping.shared import *  # noqa: F401,F403
from bot.features.shopping.shared import (  # noqa: F401
    ProductResult,
    search_shopping,
    compare_products,
    shopping_price_history,
    create_shopping_price_alert,
    list_shopping_price_alerts,
    cancel_shopping_price_alert,
    shopping_engine_status,
    check_shopping_price_alerts,
    _split_compare_query,
    _clean_query,
    _budget,
    _explicit_domain,
    _direct_digikala,
    _direct_torob,
    _direct_shopino,
    _direct_technolife,
    _direct_snappshop,
    _direct_emalls,
    _direct_basalam,
)
