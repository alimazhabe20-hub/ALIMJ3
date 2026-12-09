"""Ranking public surface."""
from bot.features.shopping.ranking import (
    _rank,
    _value_score,
    _diversify_shopping_rows,
    _ordered_source_names,
    _ensure_multi_source,
    _filter_price_outliers,
    _cross_validate_prices,
)
from bot.features.shopping.shared import _relevance  # still in shared (heavy deps)

__all__ = [
    "_rank", "_value_score", "_diversify_shopping_rows", "_ordered_source_names",
    "_ensure_multi_source", "_filter_price_outliers", "_cross_validate_prices", "_relevance",
]
