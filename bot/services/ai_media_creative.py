"""ai_media: creative responsibilities."""
from .ai_media_common import *  # noqa: F401,F403
from . import ai_media_common as _common
globals().update({k:v for k,v in _common.__dict__.items() if not k.startswith('__')})


async def generate_music(prompt: str) -> bytes:
    """
    ساخت کلیپ صوتی.
    اولویت: مدل‌های Lyria / پاسخ AUDIO در Gemini.
    اگر API موسیقی ندهد، خطای واضح برمی‌گرداند.
    """
    prompt = (prompt or "").strip()
    if not prompt:
        raise RuntimeError("توضیح موسیقی خالی است.")
    keys = _next_keys("gemini")
    if not keys:
        raise RuntimeError("برای ساخت موسیقی به کلید Gemini نیاز است.")

    models = [
        os.getenv("GEMINI_MUSIC_MODEL", "").strip(),
        "lyria-3-clip-preview",
        "lyria-3-pro-preview",
    ]
    models = [m for m in models if m]
    # حذف تکراری با حفظ ترتیب
    seen = set()
    models = [m for m in models if not (m in seen or seen.add(m))]

    errors = []
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payloads = [
        {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        },
    ]
        for key in keys:
            for payload in payloads:
                try:
                    status, data = await _post_json(url, params={"key": key}, json=payload)
                    if status >= 400:
                        errors.append(f"{model} HTTP {status}")
                        if _is_quota_error(status, data):
                            _mark_key_cooldown("gemini", key, daily=True)
                        continue
                    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
                    for part in parts:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            raw = base64.b64decode(inline["data"])
                            if raw:
                                _advance_rr("gemini")
                                return raw
                    errors.append(f"{model}: no audio part")
                except Exception as e:
                    errors.append(str(e)[:120])
    raise RuntimeError(
        "ساخت موسیقی روی این کلید/مدل در دسترس نبود. "
        "مدل Lyria باید روی پروژه Google AI Studio فعال باشد.\n"
        + " | ".join(errors[:5])
    )

async def analyze_video(
    video_bytes: bytes,
    prompt: str = "",
    *,
    mime: str = "video/mp4",
) -> str:
    """تحلیل ویدیو با Gemini؛ برای فایل بزرگ یا خطای API از فریم‌های ffmpeg استفاده می‌کند."""
    import base64
    import os
    import subprocess
    import tempfile

    text = (prompt or "").strip() or (
        "این ویدیو کوتاه را خلاصه و تحلیل کن: موضوع، افراد/اشیاء مهم، "
        "متن یا گفتار شنیده‌شده، و نکات کلیدی."
    )
    keys = _next_keys("gemini")
    if not keys:
        raise RuntimeError("برای تحلیل ویدیو به Gemini نیاز است.")

    model = os.getenv("GEMINI_VIDEO_MODEL", "gemini-2.0-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    size = len(video_bytes or b"")
    soft_limit = int(os.getenv("VIDEO_INLINE_MAX_BYTES", "12000000"))  # ~12MB
    hard_frame_max = int(os.getenv("VIDEO_FRAME_SOURCE_MAX_BYTES", "80000000"))  # 80MB source for frame extract

    async def _gemini_parts(parts: list) -> str:
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": MAX_OUTPUT},
        }
        if "GEMINI_SAFETY_SETTINGS" in globals():
            payload["safetySettings"] = GEMINI_SAFETY_SETTINGS
        errors: list[str] = []
        for key in keys:
            try:
                status, data = await _post_json(url, params={"key": key}, json=payload)
                if status >= 400:
                    if _is_quota_error(status, data):
                        _mark_key_cooldown("gemini", key, daily=True)
                    errors.append(f"HTTP {status}")
                    # 503/429 → try next key, then frames
                    continue
                cands = (data or {}).get("candidates") or []
                if not cands:
                    errors.append("empty candidates")
                    continue
                content = cands[0].get("content") or {}
                out = "".join(x.get("text", "") for x in (content.get("parts") or [])).strip()
                if out:
                    _advance_rr("gemini")
                    return out
                errors.append("empty text")
            except Exception as e:
                errors.append(str(e)[:150])
        raise RuntimeError("تحلیل ویدیو ناموفق: " + " | ".join(errors[:4]))

    def _extract_frames(src: bytes, max_frames: int = 8) -> list[bytes]:
        frames: list[bytes] = []
        with tempfile.TemporaryDirectory(prefix="rz_vid_") as td:
            inp = os.path.join(td, "input.mp4")
            with open(inp, "wb") as f:
                f.write(src)
            # هر ~۲–۳ ثانیه یک فریم، حداکثر max_frames، عرض حدود ۷۲۰
            out_pat = os.path.join(td, "f_%03d.jpg")
            cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", inp,
                "-vf", "fps=1/2.5,scale='min(720,iw)':-2",
                "-frames:v", str(max_frames),
                "-q:v", "5",
                out_pat,
            ]
            try:
                subprocess.run(cmd, check=True, timeout=45, capture_output=True)
            except Exception as exc:
                raise RuntimeError(f"استخراج فریم ناموفق: {exc}") from exc
            for name in sorted(os.listdir(td)):
                if name.startswith("f_") and name.endswith(".jpg"):
                    p = os.path.join(td, name)
                    with open(p, "rb") as fh:
                        frames.append(fh.read())
        if not frames:
            raise RuntimeError("هیچ فریمی از ویدیو استخراج نشد.")
        return frames

    # ۱) اگر کوچک است، خود ویدیو را بفرست
    if size and size <= soft_limit:
        try:
            parts = [
                {
                    "inline_data": {
                        "mime_type": mime or "video/mp4",
                        "data": base64.b64encode(video_bytes).decode("ascii"),
                    }
                },
                {"text": text},
            ]
            return await _gemini_parts(parts)
        except Exception as inline_exc:
            # به فریم‌ها می‌رویم
            logger.warning("video inline analysis failed, trying frames: %s", inline_exc)

    if size > hard_frame_max:
        raise RuntimeError(
            f"ویدیو خیلی بزرگ است ({size // 1_000_000} مگ). "
            "حد برای استخراج فریم حدود ۸۰ مگ است؛ نسخه کوتاه‌تر بفرست."
        )

    # ۲) Fallback: چند فریم کلیدی
    frames = _extract_frames(video_bytes, max_frames=int(os.getenv("VIDEO_ANALYZE_FRAMES", "8")))
    parts = []
    for fb in frames:
        parts.append(
            {
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(fb).decode("ascii"),
                }
            }
        )
    parts.append(
        {
            "text": (
                text
                + "\n\n(چند فریم نمونه‌برداری‌شده از ویدیو؛ بر اساس همین تصاویر تحلیل کن. "
                "اگر صدا در فریم‌ها نیست، روی محتوای تصویری تمرکز کن.)"
            )
        }
    )
    return await _gemini_parts(parts)

async def translate_voice(
    audio_bytes: bytes,
    *,
    target_lang: str = "en",
    filename: str = "voice.ogg",
    mime: str = "audio/ogg",
) -> tuple[str, str, bytes]:
    """ویس → متن → ترجمه → ویس مقصد. خروجی: (متن اصلی, ترجمه, audio)."""
    src_text = await speech_to_text(audio_bytes, filename=filename, mime=mime)
    target_lang = (target_lang or "en").lower()
    lang_name = {
        "en": "English",
        "fa": "Persian",
        "ar": "Arabic",
        "tr": "Turkish",
        "de": "German",
        "fr": "French",
    }.get(target_lang, target_lang)

    prompt = (
        "Translate the following text to "
        + lang_name
        + ". Return only the translation.\n\n"
        + src_text
    )
    translated = None
    options = available_model_options()
    for provider, _label, model in options:
        try:
            translated = await _call_provider(provider, 0, prompt, model)
            if translated:
                break
        except Exception:
            continue
    if not translated:
        raise RuntimeError("ترجمه ناموفق بود.")

    voice = TTS_VOICE
    if target_lang.startswith("en"):
        voice = "en-US-JennyNeural"
    elif target_lang.startswith("ar"):
        voice = "ar-SA-ZariyahNeural"
    elif target_lang.startswith("de"):
        voice = "de-DE-KatjaNeural"
    elif target_lang.startswith("fr"):
        voice = "fr-FR-DeniseNeural"
    elif target_lang.startswith("tr"):
        voice = "tr-TR-EmelNeural"
    elif target_lang.startswith("fa"):
        voice = TTS_VOICE

    audio_out = await text_to_speech(translated, voice=voice)
    return src_text, translated, audio_out
