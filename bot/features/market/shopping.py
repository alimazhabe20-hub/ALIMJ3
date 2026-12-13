"""Legacy path — re-exports layered shopping package."""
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
)

# star-import public + private helpers needed by handlers
from bot.features.shopping.shared import *  # noqa: F401,F403

# Re-bind critical private symbols (import * skips leading-underscore names)
from bot.features.shopping.shared import (  # noqa: F401
    _split_compare_query,
    _clean_query,
    _budget,
    _explicit_domain,
    _explicit_domains,
)

__all__ = [
    "ProductResult",
    "search_shopping",
    "compare_products",
    "shopping_price_history",
    "create_shopping_price_alert",
    "list_shopping_price_alerts",
    "cancel_shopping_price_alert",
    "shopping_engine_status",
    "check_shopping_price_alerts",
    "_split_compare_query",
    "_clean_query",
    "_budget",
    "_explicit_domain",
    "_explicit_domains",
]
