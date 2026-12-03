"""Stable public facade for message handlers.

New menu behavior → messages_*_menu.py / messages_routing.py
Legacy monolith kept in messages_legacy_body.py (fallback only).
"""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

# Feature waiting-handlers (stable names used elsewhere)
from bot.handlers.feature_handlers import (  # noqa: F401
    _h_date_convert, _h_age_calc, _h_birthday, _h_zodiac, _h_lunar,
    _h_date_diff, _h_age_diff, _h_event_search, _h_countdown, _h_calc,
    _h_profit, _h_currency, _h_crypto_full, _h_crypto_pos, _h_crypto_chart,
    _h_crypto_analyze, _h_distance, _h_birth_save, _h_count_text,
    _h_font_text, _h_font_all,
)

# Prefer modular router
from bot.handlers.messages_routing import text_handler as _modular_text_handler

# Legacy body (fallback if modular path errors)
from bot.handlers import messages_legacy_body as _legacy

# Helpers still imported by media_handlers / voice path (must stay on messages facade)
from bot.handlers.messages_ai import (  # noqa: F401
    _send_ai_answer,
    _send_ai_voice,
    _ask_ai_with_typing,
    _apply_voice_chat_flags,
)


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Dispatch user text: modular menus first, legacy only on unexpected failure."""
    try:
        return await _modular_text_handler(update, context)
    except Exception as exc:
        from bot.logger import logger
        logger.exception("modular text_handler failed, trying legacy: %s", exc)
        return await _legacy.text_handler(update, context)


async def media_ai_handler(update, context):
    from bot.handlers.media_handlers import media_ai_handler as _impl
    return await _impl(update, context)


async def voice_ai_handler(update, context):
    from bot.handlers.media_handlers import voice_ai_handler as _impl
    return await _impl(update, context)


async def lens_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Lens on replied photo — thin wrapper over legacy implementation if present."""
    if hasattr(_legacy, "lens_command"):
        return await _legacy.lens_command(update, context)
    if not update.message:
        return
    reply = update.message.reply_to_message
    if not reply:
        await update.message.reply_text("📷 روی یک عکس Reply کن و بعد /lens را بفرست.")
        return
    photo = reply.photo[-1] if reply.photo else None
    if not photo and getattr(reply, "document", None):
        mime = reply.document.mime_type or ""
        if mime.startswith("image/"):
            photo = reply.document
    if not photo:
        await update.message.reply_text("❌ پیام Reply شده یک تصویر نیست.")
        return
    notice = await update.message.reply_text("🔎 در حال تحلیل تصویر...")
    try:
        from bot.services.ai_service import visual_search
        tg_file = await photo.get_file()
        data = bytes(await tg_file.download_as_bytearray())
        result = await visual_search(data, caption="lens")
        await update.message.reply_text(result[:4000])
    except Exception as exc:
        await update.message.reply_text(f"❌ تحلیل تصویر انجام نشد:\n{str(exc)[:2000]}")
    finally:
        try:
            await notice.delete()
        except Exception:
            pass
