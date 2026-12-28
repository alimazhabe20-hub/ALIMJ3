"""متریک هوشمند، محدود و thread-safe برای مانیتورینگ سرعت و کیفیت پاسخ‌های گروهی."""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Dict

_lock = threading.Lock()
_stats: Dict[str, float] = defaultdict(float)
_counts: Dict[str, int] = defaultdict(int)
_MAX_KEYS = 2048


def mark(event: str, duration: float | None = None) -> None:
    """ثبت یک رویداد و در صورت وجود، مدت زمان اجرا (به ثانیه)."""
    if not event:
        return
    with _lock:
        if len(_counts) >= _MAX_KEYS and event not in _counts:
            _counts.clear()
            _stats.clear()
        _counts[event] += 1
        if duration is not None and duration >= 0:
            _stats[event + "_ms_sum"] += float(duration) * 1000.0
            _stats[event + "_ms_n"] += 1.0


def snapshot() -> dict:
    """دریافت تصویر لحظه‌ای از شمارنده‌ها و میانگین زمان‌ها (میلی‌ثانیه)."""
    with _lock:
        out = dict(_counts)
        for k, v in list(_stats.items()):
            if k.endswith("_ms_sum"):
                base = k[: -len("_ms_sum")]
                n = _stats.get(base + "_ms_n", 0.0) or 1.0
                out[base + "_avg_ms"] = round(v / n, 1)
        return out


def reset() -> None:
    """پاک‌سازی متریک‌ها (مناسب تست‌ها)."""
    with _lock:
        _counts.clear()
        _stats.clear()


class Timer:
    """کانتکست‌منیجر برای اندازه‌گیری دقیق زمان اجرا."""

    def __init__(self, event: str):
        self.event = event
        self.t0 = 0.0

    def __enter__(self) -> "Timer":
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *args) -> None:
        mark(self.event, time.perf_counter() - self.t0)
