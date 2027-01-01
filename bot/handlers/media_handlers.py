"""Media and voice Telegram handlers extracted from messages.py (V25).

async def media_ai_handler  # source-contract marker
async def voice_ai_handler  # source-contract marker

The public handler names remain available from bot.handlers.messages via thin
compatibility wrappers, so existing registrations and imports continue to work.
"""

# BEGIN MERGED LEGACY PART: media_handlers_parts/part_001_media_ai_handler.py
from telegram import Update
from telegram.ext import ContextTypes

# Auto-split part 1: media_ai_handler
async def media_ai_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تحلیل عکس و فایل در حالت دستیار هوشمند."""
    # Imported lazily to avoid a circular import with messages.py compatibility facade.
    from bot.handlers.messages import (
        _send_ai_answer, _send_ai_voice, _ask_ai_with_typing, _apply_voice_chat_flags,
    )
    if not update.message:
        return

    # Group media uses the same group gate, persistent group memory and multimodal pipeline.
    try:
        from bot.handlers.group_mode import is_group_chat
        if is_group_chat(update.effective_chat):
            from bot.handlers.group_parts.group_media import handle_group_media
            await handle_group_media(update, context)
            return
    except Exception as group_exc:
        from bot.logger import logger
        logger.warning("group media dispatch failed: %s", group_exc)
        return

    if not await check_and_rate_limit(update, context):
        return

    # در پیوی فقط حالت AI؛ در گروه با کپشن/درخواست مرتبط هم کار کند
    try:
        from bot.handlers.group_mode import is_group_chat
        in_group = is_group_chat(update.effective_chat)
    except Exception:
        in_group = False
    if not context.user_data.get("ai_mode"):
        if not in_group:
            return
        # گروه: اگر کپشن خالی و درخواست واضحی نیست، ورود نکن
        cap = ((update.message.caption if update.message else "") or "").strip()
        if not cap or not any(k in cap for k in ("ربات", "تحلیل", "اینو", "اینا", "ببین", "چیه")):
            # هنوز هم اگر فقط عکس بدون کپشن است، می‌تواند بی‌صدا رد شود
            if not cap:
                return

    user_id = update.effective_user.id
    msg = update.message
    caption = (msg.caption or "").strip()
    prompt = caption or ""

    images: list[tuple[bytes, str]] = []
    file_text = None
    filename = ""

    try:
        # ویدیو کوتاه
        if msg.video or msg.video_note:
            notice = await msg.reply_text("🎬 در حال تحلیل ویدیو...")
            try:
                v = msg.video or msg.video_note
                tg_file = await v.get_file()
                data = bytes(await tg_file.download_as_bytearray())
                mime = getattr(msg.video, "mime_type", None) or "video/mp4"
                result = await analyze_video(data, prompt, mime=mime)
                await _send_ai_answer(update, user_id, result)
            except Exception as e:
                await msg.reply_text(f"⚠️ ویدیو: {e}", reply_markup=get_ai_keyboard(user_id))
            finally:
                try:
                    await notice.delete()
                except Exception:
                    pass
            return
        # عکس
        if msg.photo:
            photo = msg.photo[-1]  # بالاترین کیفیت
            tg_file = await photo.get_file()
            data = bytes(await tg_file.download_as_bytearray())
            images.append((data, "image/jpeg"))
        # فایل / سند
        elif msg.document:
            doc = msg.document
            filename = doc.file_name or "file"
            mime = doc.mime_type or ""
            # محدودیت حجم ۱۰ مگ
            if doc.file_size and doc.file_size > 10 * 1024 * 1024:
                await msg.reply_text("❌ حجم فایل بیشتر از ۱۰ مگابایت است.")
                return
            tg_file = await doc.get_file()
            data = bytes(await tg_file.download_as_bytearray())

            if mime.startswith("image/") or filename.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp", ".gif")
            ):
                images.append((data, mime or "image/jpeg"))
            else:
                try:
                    from bot.services.v72_platform import extract_document, store_document, document_context
                    rich_doc = extract_document(data, filename, mime)
                    store_document(user_id, rich_doc)
                    file_text = document_context(rich_doc)
                except ValueError as doc_exc:
                    logger.warning("V72 document extraction rejected: %s", doc_exc)
                    file_text = _extract_text_from_bytes(data, filename, mime)
                if not file_text.strip():
                    await msg.reply_text(
                        "❌ نتوانستم متن این فایل را بخوانم.\n"
                        "فرمت‌های پشتیبانی‌شده: txt, md, csv, json, pdf, docx و عکس."
                    )
                    return
        else:
            return

        # Visual Lens: مسیر کاملاً جدا از تحلیل قدیمی عکس.
        # فقط با درخواست صریح Lens/جستجوی تصویری فعال می‌شود.
        if images and prompt and looks_like_visual_search(prompt):
            notice = await msg.reply_text("🔎 در حال بررسی تصویر با Lens محلی...")
            try:
                result = await visual_search(images[0][0], caption=prompt)
                await msg.reply_text(
                    result[:4000],
                    reply_markup=get_ai_keyboard(user_id),
                )
            finally:
                try:
                    await notice.delete()
                except Exception:
                    pass
            return

        # ویرایش تصویر: عکس + دستور ویرایش
        if images and prompt and looks_like_image_edit(prompt):
            notice = await msg.reply_text("🎨 در حال ویرایش تصویر...")
            try:
                img_bytes, mime = await generate_or_edit_image(
                    prompt,
                    source_image=images[0][0],
                    source_mime=images[0][1],
                )
                from io import BytesIO
                bio = BytesIO(img_bytes)
                bio.name = "edited.png" if "png" in mime else "edited.jpg"
                await msg.reply_photo(
                    photo=bio,
                    caption="🎨 تصویر ویرایش شد",
                    reply_markup=get_ai_keyboard(user_id),
                )
            finally:
                try:
                    await notice.delete()
                except Exception:
                    pass
            return

        # خرید از روی عکس: همه‌چیز داخل همان دستیار هوشمند انجام می‌شود.
        # ابتدا Vision فقط یک عبارت جستجوی کوتاه و قابل‌استفاده می‌سازد؛ سپس موتور خرید واقعاً وب/فروشگاه‌ها را می‌گردد.
        shopping_image_intent = bool(
            images and prompt and re.search(
                r"خرید|قیمت|فروشگاه|فروشنده|لینک|پیدا.?کن|مشابه|ارزان|سرچ|جستجو|شاپ|buy|price|shop|find",
                prompt, re.I,
            )
        )
        if images and shopping_image_intent:
            notice = await msg.reply_text("🛒 در حال تشخیص محصول و جستجوی واقعی فروشگاه‌ها...")
            try:
                vision_prompt = (
                    "این عکس یک محصول است. فقط یک عبارت جستجوی کوتاه برای پیدا کردن همین محصول یا مشابه نزدیک آن بنویس. "
                    "برند، مدل، نوع محصول، رنگ، جنس، طرح و ویژگی‌های قابل‌تشخیص را وارد کن. "
                    "حداکثر 18 کلمه؛ بدون توضیح، بدون قیمت و بدون جمله اضافی."
                )
                search_query, _ = await ask_ai_media(
                    user_id, vision_prompt, images=images, file_text=file_text, filename=filename
                )
                search_query = re.sub(r"[\n\r]+", " ", (search_query or "")).strip()[:500]
                if not search_query:
                    search_query = prompt[:500]

                from bot.features.market.shopping import search_shopping
                shopping_result = await search_shopping(
                    query=search_query, source="all", max_results=10, user_id=user_id
                )
                # اگر موتور خرید هیچ لینک واقعی نداد، Lens وب را به‌عنوان fallback اجرا کن.
                if "🔗" not in shopping_result:
                    shopping_result = await visual_search(
                        images[0][0], caption=search_query, include_web=True
                    )
                await msg.reply_text(
                    "🛒 جستجوی خرید بر اساس عکس\n\n" + shopping_result[:7000],
                    reply_markup=get_ai_keyboard(user_id),
                )
            finally:
                try:
                    await notice.delete()
                except Exception:
                    pass
            return

        notice = await msg.reply_text("✍️ در حال تحلیل...")
        try:
            prompt = enhance_ocr_prompt(prompt, bool(images))
            answer, provider = await ask_ai_media(
                user_id,
                prompt,
                images=images or None,
                file_text=file_text,
                filename=filename,
            )
            await msg.reply_text(
                f"🤖 {answer}",
                reply_markup=get_ai_keyboard(user_id),
            )
        finally:
            try:
                await notice.delete()
            except Exception:
                pass
    except Exception as exc:
        await msg.reply_text(
            "❌ تحلیل ممکن نشد.\n\n" + str(exc)[:2500],
            reply_markup=get_ai_keyboard(user_id),
        )

# END MERGED LEGACY PART: 
# BEGIN MERGED LEGACY PART: media_handlers_parts/part_002_voice_ai_handler.py
from telegram import Update
from telegram.ext import ContextTypes

# Auto-split part 2: voice_ai_handler
async def voice_ai_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ویس/صوت ورودی کاربر → متن → جواب AI (و در صورت تمایل ویس خروجی)."""
    import re
    # Imported lazily to avoid a circular import with messages.py compatibility facade.
    from bot.handlers.messages import (
        _send_ai_answer, _send_ai_voice, _ask_ai_with_typing, _apply_voice_chat_flags,
    )
    if not update.message:
        return

    # Group voice/audio is transcribed and answered in the group context, independent of private AI mode.
    try:
        from bot.handlers.group_mode import is_group_chat
        if is_group_chat(update.effective_chat):
            from bot.handlers.group_parts.group_media import handle_group_media
            await handle_group_media(update, context)
            return
    except Exception as group_exc:
        from bot.logger import logger
        logger.warning("group voice dispatch failed: %s", group_exc)
        return

    if not await check_and_rate_limit(update, context):
        return
    if not context.user_data.get("ai_mode"):
        return

    user_id = update.effective_user.id
    msg = update.message
    caption = (msg.caption or "").strip()
    chat_id = update.effective_chat.id if update.effective_chat else None

    try:
        if msg.voice:
            tg_file = await msg.voice.get_file()
            data = bytes(await tg_file.download_as_bytearray())
            filename, mime = "voice.ogg", "audio/ogg"
        elif msg.audio:
            # فایل music/audio — ربات واقعاً «گوش می‌دهد»: متادیتا + AudD + متن
            try:
                from bot.services.music_recognize import (
                    parse_audio_display_title,
                    remember_song,
                    wants_lyrics,
                    fetch_lyrics,
                    format_song_card,
                    identify_and_lyrics,
                )
                tg_file = await msg.audio.get_file()
                data = bytes(await tg_file.download_as_bytearray())
                filename = msg.audio.file_name or "audio.mp3"
                mime = msg.audio.mime_type or "audio/mpeg"

                meta = parse_audio_display_title(
                    getattr(msg.audio, "title", None) or "",
                    getattr(msg.audio, "performer", None) or "",
                )
                if not meta.get("title"):
                    fn = (msg.audio.file_name or "").rsplit(".", 1)[0].strip()
                    if fn:
                        meta = parse_audio_display_title(fn, "")

                notice = await msg.reply_text("🎧 در حال گوش دادن به آهنگ...")
                try:
                    card = None
                    # ۱) اگر متادیتا داریم → متن
                    if meta.get("title"):
                        if chat_id:
                            remember_song(chat_id, meta)
                        lyrics = fetch_lyrics(meta.get("artist") or "", meta.get("title") or "")
                        card = format_song_card(meta, lyrics)
                    # ۲) اگر متادیتا ضعیف/بدون متن → AudD روی خود صدا
                    if (not meta.get("title")) or (card and "پیدا نشد" in card):
                        try:
                            audd_card = identify_and_lyrics(
                                data,
                                filename=filename,
                                mime=mime,
                                want_lyrics=True,
                                chat_id=chat_id,
                            )
                            if audd_card and "پیدا نشد" not in audd_card:
                                card = audd_card
                        except Exception as _audd_exc:
                            from bot.logger import logger as _lg
                            _lg.debug("audd listen failed: %s", _audd_exc)

                    if card:
                        await msg.reply_text(card)
                        # ذخیره برای AI تا در ادامه مکالمه بداند چه آهنگی شنیده
                        if context.user_data is not None:
                            context.user_data["last_heard_song"] = card[:1500]
                        try:
                            from bot.services.music_recognize import (
                                extract_lyrics_block,
                                remember_lyrics,
                                store_lyrics_for_translate,
                            )
                            ly = extract_lyrics_block(card)
                            if ly:
                                remember_lyrics(
                                    chat_id,
                                    ly,
                                    meta if isinstance(meta, dict) else {},
                                )
                                store_lyrics_for_translate(card, ly)
                                if context.user_data is not None:
                                    context.user_data["last_lyrics_en"] = ly[:8000]
                        except Exception:
                            pass
                    else:
                        await msg.reply_text(
                            "🎵 فایل آهنگ را شنیدم ولی شناسایی کامل نشد.\n"
                            "نام خواننده و عنوان را بنویس تا متن را پیدا کنم."
                        )
                finally:
                    try:
                        await notice.delete()
                    except Exception:
                        pass
                return
            except Exception as _song_meta_exc:
                from bot.logger import logger as _lg
                _lg.warning("audio music path failed: %s", _song_meta_exc)
                try:
                    await msg.reply_text(
                        "🎵 فایل آهنگ دریافت شد.\nبرای متن بنویس: «متن آهنگ» یا «متنس بفرست»"
                    )
                except Exception:
                    pass
                return
        elif msg.video_note:
            # دایره ویدیویی — فقط صدا را نداریم؛ رد می‌کنیم یا download full
            await msg.reply_text("لطفاً ویس معمولی بفرست (نه ویدیو نوت).")
            return
        else:
            return

        if len(data) > 15 * 1024 * 1024:
            await msg.reply_text("❌ حجم ویس خیلی زیاد است.")
            return

        notice = await msg.reply_text("🎧 در حال پیاده‌سازی ویس...")
        try:
            transcript = await speech_to_text(data, filename=filename, mime=mime)
        finally:
            try:
                await notice.delete()
            except Exception:
                pass

        # اگر STT برای فایل موسیقی چیزی نفهمید ولی عنوان داشت، همان را نگه دار
        if not transcript:
            await msg.reply_text("❌ چیزی از ویس متوجه نشدم. دوباره واضح‌تر بفرست.")
            return

        # اگر خروجی STT شبیه نویز موسیقی است → مسیر «گوش دادن به آهنگ»
        _tr_compact = re.sub(r"\s+", " ", (transcript or "")).strip()
        _music_noise = bool(
            re.fullmatch(r"(?:موسیقی\s*){2,}", _tr_compact)
            or re.fullmatch(r"(?:music\s*){2,}", _tr_compact, re.I)
            or (len(set(_tr_compact.split())) <= 2 and "موسیقی" in _tr_compact)
        )
        if _music_noise and msg.voice:
            notice2 = await msg.reply_text("🎧 به نظر می‌رسد این یک آهنگ است؛ در حال شناسایی...")
            try:
                from bot.services.music_recognize import identify_and_lyrics
                card = identify_and_lyrics(
                    data,
                    filename=filename,
                    mime=mime,
                    want_lyrics=True,
                    chat_id=chat_id,
                )
                await msg.reply_text(card)
                if context.user_data is not None:
                    context.user_data["last_heard_song"] = (card or "")[:1500]
            except Exception as _mexc:
                await msg.reply_text(
                    "این صدا بیشتر شبیه موسیقی بود ولی شناسایی نشد.\n"
                    "فایل را به‌صورت Audio بفرست یا نام آهنگ را بنویس."
                )
                from bot.logger import logger as _lg
                _lg.debug("voice-as-music failed: %s", _mexc)
            finally:
                try:
                    await notice2.delete()
                except Exception:
                    pass
            return

        # اگر کپشن داشت به متن اضافه کن
        user_text = transcript
        if caption:
            user_text = caption + "\n\n(متن ویس): " + transcript
        # اگر قبلاً آهنگی شنیده شده، به AI زمینه بده
        if context.user_data and context.user_data.get("last_heard_song"):
            user_text = (
                user_text
                + "\n\n[آخرین آهنگی که ربات شنیده]\n"
                + str(context.user_data.get("last_heard_song"))[:800]
            )

        await msg.reply_text("📝 شنیدم:\n" + transcript)

        # تشخیص احساس فقط اگر کاربر خواسته باشد
        want_emo = wants_emotion_analysis(caption) or wants_emotion_analysis(transcript)
        if want_emo:
            try:
                emo_notice = await msg.reply_text("💗 در حال تشخیص احساس از صدا...")
                emotion = await analyze_voice_emotion(
                    data, transcript=transcript, filename=filename, mime=mime
                )
                try:
                    await emo_notice.delete()
                except Exception:
                    pass
                await msg.reply_text("🎭 تحلیل احساس صدا:\n" + emotion)
                user_text = (
                    user_text
                    + "\n\n[تحلیل احساس صدای کاربر]\n"
                    + emotion
                )
            except Exception as ee:
                try:
                    await emo_notice.delete()
                except Exception:
                    pass
                from bot.logger import logger
                logger.warning("emotion detect failed: %s", ee)

        # حالت مکالمه ویسی از روی متن ویس یا کپشن
        combined_for_mode = ((caption or "") + " " + (transcript or "")).strip()
        mode_msg = _apply_voice_chat_flags(context, combined_for_mode)
        if mode_msg:
            await msg.reply_text(mode_msg, reply_markup=get_ai_keyboard(user_id))

        # ورودی ویس به خودی خود مکالمه را به سمت ویس می‌برد
        if not context.user_data.get("ai_voice_chat"):
            # اگر گفت ویس حرف بزنیم یا کلاً ویس فرستاد برای گپ، حالت را نرم روشن کن
            if wants_voice_chat_mode(combined_for_mode):
                context.user_data["ai_voice_chat"] = True

        explicit_voice = bool(
            wants_voice_reply(caption or "")
            or wants_voice_reply(transcript or "")
            or context.user_data.get("ai_always_voice")
        )
        voice_chat = bool(context.user_data.get("ai_voice_chat"))

        # اگر فقط درخواست شروع حالت ویس بود
        if mode_msg and wants_voice_chat_mode(combined_for_mode) and len(transcript) < 50:
            try:
                await _send_ai_voice(
                    msg,
                    "باشه، با ویس حرف می‌زنیم. هر وقت خواستی بگو.",
                    user_id,
                )
            except Exception as ve:
                await msg.reply_text(f"⚠️ {ve}")
            return

        # ترجمه زنده ویس
        import re as _re
        tr = _re.search(
            r"ترجمه\s*(به)?\s*(انگلیسی|فارسی|عربی|ترکی|آلمانی|فرانسوی|en|fa|ar|tr|de|fr)?",
            (caption or "") + " " + (transcript or ""),
            _re.I,
        )
        if tr or _re.search(r"\btranslate\b", (caption or ""), _re.I):
            lang_map = {
                "انگلیسی": "en", "en": "en", "فارسی": "fa", "fa": "fa",
                "عربی": "ar", "ar": "ar", "ترکی": "tr", "tr": "tr",
                "آلمانی": "de", "de": "de", "فرانسوی": "fr", "fr": "fr",
            }
            target = "en"
            if tr and tr.group(2):
                target = lang_map.get(tr.group(2).lower(), "en")
            notice = await msg.reply_text("🌐 در حال ترجمه ویس...")
            try:
                src, dst, audio = await translate_voice(
                    data, target_lang=target, filename=filename, mime=mime
                )
                await msg.reply_text(f"📝 اصلی:\n{src}\n\n🌐 ترجمه:\n{dst}")
                from io import BytesIO
                bio = BytesIO(audio)
                bio.name = "tr.mp3"
                await msg.reply_audio(audio=bio, caption="🔊 ترجمه صوتی")
            except Exception as e:
                await msg.reply_text(f"⚠️ ترجمه: {e}")
            finally:
                try:
                    await notice.delete()
                except Exception:
                    pass
            return

        answer, provider = await _ask_ai_with_typing(
            update, context, user_id, user_text
        )
        if not (context.user_data or {}).get("_ai_already_sent"):
            await _send_ai_answer(update, user_id, answer)
        if context.user_data is not None:
            context.user_data.pop("_ai_already_sent", None)
        if should_auto_voice_reply(
            user_text,
            answer,
            input_was_voice=True,
            explicit_voice=explicit_voice,
            voice_chat_mode=bool(voice_chat),  # فقط اگر حالت ویس روشن باشد
        ):
            try:
                await _send_ai_voice(
                    msg, answer, user_id
                )
            except Exception as ve:
                await msg.reply_text(f"⚠️ ویس خروجی ساخته نشد: {ve}")
    except Exception as exc:
        await msg.reply_text(
            "❌ پردازش ویس ممکن نشد.\n\n" + str(exc)[:2500],
            reply_markup=get_ai_keyboard(user_id),
        )

# END MERGED LEGACY PART: 
from io import BytesIO
import re

from telegram import Update
from telegram.ext import ContextTypes

from bot.handlers.middleware import check_and_rate_limit
from bot.logger import logger
from bot.services.ai_service import (
    _extract_text_from_bytes, ask_ai_media, analyze_video, generate_or_edit_image,
    looks_like_image_edit, speech_to_text,
    analyze_voice_emotion, should_auto_voice_reply, wants_voice_reply,
    wants_voice_chat_mode, wants_end_voice_chat, is_voice_only_request,
    translate_voice, wants_emotion_analysis,
)
from bot.services.ai_extras import enhance_ocr_prompt
from bot.services.visual_search import looks_like_visual_search
from bot.features.market.shopping import search_shopping
from bot.services.visual_search import visual_search
from bot.utils.helpers import get_ai_keyboard

