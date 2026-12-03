"""Shopping shared facade.

Implementation lives in shop_shared_legacy. Explicit binding so names
starting with underscore (e.g. _clean_query) are importable.
"""
from __future__ import annotations

from bot.features.shopping import shop_shared_legacy as _impl

for _name in dir(_impl):
    if _name.startswith("__"):
        continue
    globals()[_name] = getattr(_impl, _name)
del _name, _impl
