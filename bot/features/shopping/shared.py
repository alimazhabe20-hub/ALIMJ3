"""Shopping shared facade.

Implementation lives in ``shop_shared_legacy`` (unique name, no collision).
All historical imports of ``bot.features.shopping.shared`` stay valid.
"""
from __future__ import annotations

from bot.features.shopping.shop_shared_legacy import *  # noqa: F401,F403
from bot.features.shopping import shop_shared_legacy as _impl

# Explicit re-bind of commonly imported private helpers (star-import is enough
# for most callers; this list documents the stable surface).
_EXPORT_NAMES = [n for n in dir(_impl) if not n.startswith("__")]
globals().update({n: getattr(_impl, n) for n in _EXPORT_NAMES})
