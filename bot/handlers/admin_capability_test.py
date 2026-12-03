"""Admin-only full capability test command.

Usage (admins only):
  /testall
  /diag
  /capability_test

Runs bounded probes across core bot systems and returns a scorecard.
"""
from __future__ import annotations

import asyncio
import importlib
import os
import shutil
import time
from typing import Any, Awaitable, Callable

from telegram import Update
from telegram.ext import ContextTypes

from bot.config import config
from bot.logger import logger


def _is_admin(user_id: int | None) -> bool:
    if not user_id:
        return False
    admins = getattr(config, "ADMIN_IDS", None) or []
    return user_id in admins


async def _run_step(
    name: str,
    coro_factory: Callable[[], Awaitable[Any]],
    *,
    timeout: float = 12.0,
) -> tuple[str, str, float]:
    """Return (status, detail, seconds). status: OK|FAIL|SKIP."""
    t0 = time.perf_counter()
    try:
        result = await asyncio.wait_for(coro_factory(), timeout=timeout)
        dt = time.perf_counter() - t0
        if isinstance(result, tuple) and len(result) == 2:
            ok, detail = result
            return ("OK" if ok else "FAIL", str(detail)[:180], dt)
        if result is False:
            return "FAIL", "false", dt
        if result is True or result is None:
            return "OK", "ok", dt
        return "OK", str(result)[:180], dt
    except asyncio.TimeoutError:
        return "FAIL", f"timeout>{timeout:.0f}s", time.perf_counter() - t0
    except Exception as exc:
        return "FAIL", f"{type(exc).__name__}: {str(exc)[:140]}", time.perf_counter() - t0


def _mask(value: str, keep: int = 4) -> str:
    v = (value or "").strip()
    if not v:
        return "—"
    if len(v) <= keep:
        return "*" * len(v)
    return v[:keep] + "…" + ("*" * min(6, len(v) - keep))


async def _test_config() -> tuple[bool, str]:
    admins = list(getattr(config, "ADMIN_IDS", []) or [])
    token = (getattr(config, "BOT_TOKEN", None) or os.getenv("BOT_TOKEN") or "").strip()
    has_token = bool(token)
    return has_token and bool(admins), f"admins={len(admins)} token={'yes' if has_token else 'NO'}"


async def _test_database() -> tuple[bool, str]:
    from bot.database import DB_PATH, _user_count, get_user_city

    n = int(_user_count(DB_PATH) or 0)
    # light read
    _ = get_user_city(admins[0]) if (admins := list(getattr(config, "ADMIN_IDS", []) or [])) else None
    return True, f"users={n} db={os.path.basename(str(DB_PATH))}"


async def _test_imports() -> tuple[bool, str]:
    modules = [
        "bot.handlers.messages",
        "bot.handlers.messages_routing",
        "bot.handlers.media_handlers",
        "bot.features.shopping.shared",
        "bot.features.shopping.shop_intent_match",
        "bot.features.shopping.shop_source_maps",
        "bot.services.ai_media",
        "bot.services.ai_service",
        "bot.handlers.group_parts.fast_path",
    ]
    failed = []
    for m in modules:
        try:
            importlib.import_module(m)
        except Exception as exc:
            failed.append(f"{m.split('.')[-1]}:{type(exc).__name__}")
    if failed:
        return False, " | ".join(failed[:4])
    return True, f"modules={len(modules)}"


async def _test_shopping() -> tuple[bool, str]:
    from bot.features.shopping.shared import search_shopping, IRAN_ALIASES, _clean_query, _budget

    q = "شلوار کارگو زیر دو میلیون"
    b = _budget(q)
    cq = _clean_query(q)
    if not IRAN_ALIASES:
        return False, "IRAN_ALIASES empty"
    # real search can be slow; keep timeout outer
    text = await search_shopping(cq or q, user_id=0, max_results=3)
    if not text or "پیدا نشد" in str(text) and "دیجی" not in str(text):
        # empty is still a valid function response; treat very short as soft fail
        if not text or len(str(text)) < 40:
            return False, f"empty/short budget={b}"
    return True, f"budget={b} len={len(str(text))} aliases={len(IRAN_ALIASES)}"


async def _test_market_gold() -> tuple[bool, str]:
    try:
        from bot.features.market.finance import get_gold_price
        data = await get_gold_price()
        return True, str(data)[:120]
    except Exception:
        # fallback names across versions
        from bot.features.market import finance
        for name in ("gold_price", "get_price_gold", "fetch_gold", "get_gold"):
            fn = getattr(finance, name, None)
            if callable(fn):
                data = await fn() if asyncio.iscoroutinefunction(fn) else fn()
                return True, str(data)[:120]
        raise


async def _test_weather() -> tuple[bool, str]:
    try:
        from bot.features.weather.features_weather_weather_extra import get_weather
        out = await get_weather("تهران")
        return bool(out), str(out)[:120]
    except Exception:
        from bot.api import weather as weather_api
        for name in ("get_weather", "fetch_weather", "weather_for_city"):
            fn = getattr(weather_api, name, None)
            if callable(fn):
                out = await fn("تهران") if asyncio.iscoroutinefunction(fn) else fn("تهران")
                return bool(out), str(out)[:120]
        raise


async def _test_ai_keys() -> tuple[bool, str]:
    gem = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_KEYS"))
    groq = bool(os.getenv("GROQ_API_KEY") or os.getenv("GROQ_KEYS"))
    owr = bool(os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_KEYS"))
    video_model = os.getenv("GEMINI_VIDEO_MODEL", "gemini-2.0-flash")
    ok = gem or groq or owr
    return ok, f"gemini={'Y' if gem else 'n'} groq={'Y' if groq else 'n'} openrouter={'Y' if owr else 'n'} video_model={video_model}"


async def _test_ai_ping() -> tuple[bool, str]:
    """Very small text completion if any provider works."""
    from bot.services.ai_service import ask_ai

    ans = await ask_ai(0, "فقط بنویس: OK")
    if isinstance(ans, tuple):
        text = ans[0]
    else:
        text = ans
    text = (text or "").strip()
    return bool(text), (text[:80] or "empty")


async def _test_ffmpeg() -> tuple[bool, str]:
    path = shutil.which("ffmpeg")
    return bool(path), path or "ffmpeg not found"


async def _test_ytdlp() -> tuple[bool, str]:
    try:
        import yt_dlp  # noqa: F401
        return True, f"yt_dlp={getattr(yt_dlp, 'version', lambda: '?')() if callable(getattr(yt_dlp, 'version', None)) else 'ok'}"
    except Exception as exc:
        return False, str(exc)[:100]


async def _test_calendar() -> tuple[bool, str]:
    try:
        from bot.features.market.economic_calendar import get_economic_calendar
        rows = await get_economic_calendar()
        n = len(rows) if rows is not None else 0
        return n > 0, f"events={n}"
    except Exception:
        from bot.features.market import economic_calendar as ec
        for name in ("fetch_events", "get_events", "load_calendar"):
            fn = getattr(ec, name, None)
            if callable(fn):
                rows = await fn() if asyncio.iscoroutinefunction(fn) else fn()
                n = len(rows) if rows is not None else 0
                return n > 0, f"events={n}"
        raise


async def _test_religious() -> tuple[bool, str]:
    try:
        from bot.features.religious.istikhara import istikhara_by_page
        out = istikhara_by_page(1) if callable(istikhara_by_page) else None
        return bool(out), "istikhara_page_ok"
    except Exception:
        from bot.features.religious import istikhara as ik
        for name in ("istikhara", "get_istikhara", "istikhara_by_page"):
            fn = getattr(ik, name, None)
            if callable(fn):
                out = fn(1) if name.endswith("page") else fn(0)
                if asyncio.iscoroutinefunction(fn):
                    out = await fn(1)
                return bool(out), name
        raise


async def _test_date_tools() -> tuple[bool, str]:
    from bot.features.date.features_date_date_tools import nowruz_countdown, month_calendar
    a = nowruz_countdown()
    b = month_calendar()
    return bool(a and b), f"nowruz_len={len(str(a))} month_len={len(str(b))}"


async def run_capability_suite() -> str:
    steps: list[tuple[str, Callable[[], Awaitable[Any]], float]] = [
        ("config", _test_config, 5),
        ("imports", _test_imports, 8),
        ("database", _test_database, 5),
        ("ffmpeg", _test_ffmpeg, 3),
        ("yt-dlp", _test_ytdlp, 5),
        ("ai_keys", _test_ai_keys, 3),
        ("date", _test_date_tools, 5),
        ("religious", _test_religious, 6),
        ("market_gold", _test_market_gold, 15),
        ("weather", _test_weather, 15),
        ("calendar", _test_calendar, 20),
        ("shopping", _test_shopping, 45),
        ("ai_ping", _test_ai_ping, 25),
    ]

    lines = ["🧪 <b>گزارش تست قابلیت‌های ربات</b>", "────────────"]
    ok_n = fail_n = skip_n = 0
    total_t0 = time.perf_counter()

    for name, factory, timeout in steps:
        status, detail, dt = await _run_step(name, factory, timeout=timeout)
        if status == "OK":
            ok_n += 1
            mark = "✅"
        elif status == "SKIP":
            skip_n += 1
            mark = "⏭"
        else:
            fail_n += 1
            mark = "❌"
        lines.append(f"{mark} <b>{name}</b> ({dt:.1f}s)\n<code>{detail}</code>")

    total_dt = time.perf_counter() - total_t0
    score = int(100 * ok_n / max(1, ok_n + fail_n))
    lines.append("────────────")
    lines.append(
        f"📊 نتیجه: ✅{ok_n}  ❌{fail_n}  ⏭{skip_n}  |  امتیاز <b>{score}%</b>  |  ⏱ {total_dt:.1f}s"
    )
    if fail_n:
        lines.append("⚠️ موارد قرمز را اول درست کن (معمولاً import / مدل AI / منبع خرید).")
    else:
        lines.append("✨ همهٔ تست‌های اجباری سبز بودند.")
    return "\n".join(lines)


async def testall_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin-only: probe major bot capabilities and return a scorecard."""
    user = update.effective_user
    msg = update.effective_message
    if not msg or not user:
        return
    if not _is_admin(user.id):
        await msg.reply_text("⛔ این دستور فقط برای ادمین است.")
        return

    notice = await msg.reply_text("🧪 در حال تست قابلیت‌ها… چند لحظه صبر کن.")
    try:
        report = await run_capability_suite()
        # Telegram message limit
        if len(report) > 4000:
            chunks = [report[i : i + 3800] for i in range(0, len(report), 3800)]
            await msg.reply_text(chunks[0], parse_mode="HTML")
            for ch in chunks[1:]:
                await msg.reply_text(ch, parse_mode="HTML")
        else:
            await msg.reply_text(report, parse_mode="HTML")
    except Exception as exc:
        logger.exception("testall failed: %s", exc)
        await msg.reply_text(f"❌ خودِ تست‌رanner خطا داد:\n<code>{type(exc).__name__}: {exc}</code>", parse_mode="HTML")
    finally:
        try:
            await notice.delete()
        except Exception:
            pass
