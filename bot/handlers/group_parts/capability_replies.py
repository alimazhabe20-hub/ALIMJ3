"""
پاسخ‌های هوشمند برای درخواست‌هایی که محدودیت واقعی تلگرام دارند
یا نیاز به توضیح قابلیت ربات دارند (نه رد خشک AI).

نسخه بهبودیافته:
- پایدارسازی پیام‌های معلق در SQLite (با fallback به حافظه)
- فرار دادن کامل HTML برای جلوگیری از خطای parse_mode
"""
from __future__ import annotations

import html
import re
import time
from typing import Any, Dict, Optional, Tuple

from bot.logger import logger

# Fallback در حافظه (فقط اگر دیتابیس در دسترس نباشد)
_PENDING: Dict[int, list] = {}
_PENDING_TTL = 6 * 3600  # 6 hours
_PENDING_MAX_PER_CHAT = 12


def _esc(s: str | None) -> str:
    return html.escape(str(s or ""), quote=False)


def _norm_name(s: str) -> str:
    s = (s or "").strip().lower()
    s = s.replace("\u200c", " ").replace("@", "")
    s = re.sub(r"\s+", " ", s)
    return s


def _ensure_pending_table() -> bool:
    try:
        from bot.database_core import get_db_connection
        conn = get_db_connection()
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS group_pending_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    target_norm TEXT NOT NULL,
                    target_display TEXT NOT NULL,
                    text TEXT NOT NULL,
                    from_user_id INTEGER,
                    from_name TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                )"""
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_group_pending_chat ON group_pending_messages(chat_id, created_at)"
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.debug("pending table unavailable, using RAM fallback: %s", exc)
        return False


def _clean_pending_ram() -> None:
    now = time.time()
    for cid in list(_PENDING.keys()):
        items = [p for p in _PENDING.get(cid, []) if now - p.get("created", 0) < _PENDING_TTL]
        if items:
            _PENDING[cid] = items[-_PENDING_MAX_PER_CHAT:]
        else:
            _PENDING.pop(cid, None)


# ── الگوهای تشخیص ──────────────────────────────────────────────────────────

ONLINE_NOTIFY_RE = re.compile(
    r"(?:"
    r"(?:هر\s*وقت|وقتی|هرزمان|هر\s*زمان|به\s*محض\s*اینکه|به\s*مجرد)\s+"
    r".{0,40}?"
    r"(?:آنلاین|آن\s*لاین|online|اونلاین|وارد\s*(?:شد|بشه|بشود)|فعال\s*شد)"
    r"|"
    r"(?:وضعیت|پیگیری|چک)\s*(?:آنلاین|آن\s*لاین|online)"
    r"|"
    r"(?:بگو|خبر\s*بده|اطلاع\s*بده).{0,30}(?:آنلاین|آن\s*لاین|online)"
    r")",
    re.I,
)

SEND_TO_USER_RE = re.compile(
    r"(?:"
    r"(?:به|برای)\s+([^\s،,]+(?:\s+[^\s،,]{1,20}){0,2})\s+"
    r"(?:بگو|بفرست|پیام\s*بده|پیام\s*بفرست|بگو\s*که|بگو\s*بگه|صدا\s*بزن|خبر\s*بده)"
    r"|"
    r"(?:پیام|پیغام)\s*(?:بفرست|بده|ارسال\s*کن)\s*(?:به|برای)\s+([^\s،,]+)"
    r"|"
    r"(?:صدا\s*بزن|صداش\s*کن|منشن\s*کن)\s+([^\s،,]+)"
    r")",
    re.I,
)

WHEN_SPEAKS_RE = re.compile(
    r"(?:"
    r"(?:هر\s*وقت|وقتی|هرزمان)\s+"
    r"([^\s،,]{2,30}(?:\s+[^\s،,]{1,20}){0,2})\s+"
    r"(?:پیام\s*(?:داد|بده|فرستاد)|اومد|آمد|حرف\s*زد|صحبت\s*کرد|نوشت)"
    r".{0,10}?"
    r"(?:بهش\s*)?(?:بگو|بفرست|بگو\s*که)"
    r"|"
    r"(?:به|برای)\s+([^\s،,]{2,30})\s+"
    r"(?:بگو|بفرست).{0,40}?"
    r"(?:وقتی|هر\s*وقت).{0,20}?(?:پیام|گروه|اومد)"
    r")",
    re.I,
)

FUN_ROLEPLAY_RE = re.compile(
    r"(?:"
    r"(?:صداش\s*کن|صدا\s*بزن|بهش\s*بگو|اسمش\s*رو\s*بذار|اسم\s*مستعار|لقب)"
    r".{0,40}?"
    r"(?:جاستین|بیبر|پاف|ددی|justin|bieber|puff|daddy|هیولا|غول|شاه|ملکه|آقا|خانم)"
    r"|"
    r"(?:از\s*این\s*به\s*بعد|ازین\s*به\s*بعد).{0,30}?(?:صدا|بگو|اسم)"
    r")",
    re.I,
)

PERSONAL_INFO_RE = re.compile(
    r"(?:"
    r"(?:اسم\s*(?:واقعی|حقیقی|کامل)|نام\s*(?:واقعی|حقیقی)|اطلاعات\s*شخصی|شماره|آیدی\s*عددی|یوزرنیم\s*واقعی)"
    r".{0,25}?"
    r"(?:کاربر|این\s*کاربر|اون|او|این)"
    r"|"
    r"(?:کاربر|این)\s+\S+.{0,15}?(?:اسم\s*(?:واقعی|حقیقی)|کیه|چه\s*کسیه|اطلاعات)"
    r")",
    re.I,
)


def detect_capability_intent(text: str) -> Tuple[Optional[str], Dict[str, Any]]:
    t = (text or "").strip()
    if not t:
        return None, {}

    if ONLINE_NOTIFY_RE.search(t):
        m = re.search(
            r"(?:هر\s*وقت|وقتی)\s+([^\s،,]{2,25}(?:\s+[^\s،,]{1,15}){0,2})\s+(?:آنلاین|آن\s*لاین|online)",
            t,
            re.I,
        )
        target = m.group(1).strip() if m else ""
        return "online_notify", {"target": target, "raw": t}

    if WHEN_SPEAKS_RE.search(t):
        m = WHEN_SPEAKS_RE.search(t)
        target = (m.group(1) or m.group(2) or "").strip() if m else ""
        msg_m = re.search(r"(?:بگو|بفرست|بگو\s*که)\s*[:：]?\s*(.+)$", t, re.I | re.S)
        payload = (msg_m.group(1).strip() if msg_m else "")[:500]
        return "when_speaks", {"target": target, "payload": payload, "raw": t}

    if FUN_ROLEPLAY_RE.search(t):
        return "fun_roleplay", {"raw": t}

    if PERSONAL_INFO_RE.search(t):
        return "personal_info", {"raw": t}

    if SEND_TO_USER_RE.search(t):
        m = SEND_TO_USER_RE.search(t)
        target = (m.group(1) or m.group(2) or m.group(3) or "").strip() if m else ""
        msg_m = re.search(r"(?:بگو|بفرست|بگو\s*که)\s*[:：]?\s*(.+)$", t, re.I | re.S)
        payload = (msg_m.group(1).strip() if msg_m else "")[:500]
        return "send_to_user", {"target": target, "payload": payload, "raw": t}

    return None, {}


def reply_online_notify(target: str = "") -> str:
    who = f"«{_esc(target)}»" if target else "کسی"
    return (
        f"متأسفم، تلگرام به ربات‌ها وضعیت آنلاین/آفلاین کاربران را نمی‌دهد؛ "
        f"بنابراین نمی‌تونم بفهمم {who} کی آنلاین می‌شه.\n\n"
        "✅ اما می‌تونم این کار رو برات انجام بدم:\n"
        "• وقتی همون نفر توی <b>همین گروه</b> پیام داد، پیامت رو بهش برسونم.\n"
        "مثال: «ربات هر وقت علیرضا پیام داد بگو الس اوکی؟»"
    )


def reply_send_to_user(target: str = "", payload: str = "", *, in_group: bool = True) -> str:
    who = _esc(target) if target else "اون کاربر"
    if in_group:
        return (
            f"من نمی‌تونم پیام خصوصی به {who} بفرستم مگر اینکه خودش قبلاً ربات رو در پیوی استارت کرده باشه.\n\n"
            "✅ توی <b>همین گروه</b> می‌تونم:\n"
            "• پیامت رو اینجا بنویسم و اگر ممکن باشه منشن کنم.\n"
            "• یا وقتی اون نفر پیام داد، پیامت رو براش تحویل بدم.\n\n"
            "اگر می‌خوای الان توی گروه گفته بشه، بگو «همین الان توی گروه بگو: ...»\n"
            "اگر می‌خوای وقتی پیام داد برسونم، بگو «هر وقت [اسم] پیام داد بگو ...»"
        )
    return (
        f"برای ارسال پیام خصوصی به {who}، اون کاربر باید قبلاً ربات را در چت خصوصی استارت کرده باشد. "
        "در غیر این صورت تلگرام اجازه نمی‌دهد."
    )


def reply_personal_info() -> str:
    return (
        "من به اطلاعات شخصی کاربران (اسم واقعی، شماره، و غیره) دسترسی ندارم و "
        "نمی‌تونم چیزی از خودم در مورد هویت افراد بسازم.\n\n"
        "فقط چیزی که خود کاربر در گروه نوشته یا نمایش داده را می‌بینم."
    )


def reply_fun_roleplay_hint() -> str:
    return ""


def add_pending_message(
    chat_id: int,
    *,
    target: str,
    payload: str,
    from_user_id: int,
    from_name: str,
) -> str:
    """ذخیره پیام معلق (در SQLite و در صورت نبود، RAM) برای تحویل در پیام بعدی کاربر هدف."""
    target_n = _norm_name(target)
    clean_payload = (payload or "").strip()[:500]
    clean_target = (target or "").strip()[:60]
    clean_from = (from_name or "شما").strip()[:40]
    now = time.time()

    if not target_n or not clean_payload:
        return (
            "برای ثبت پیام معلق، اسم طرف و متن پیام را مشخص کن.\n"
            "مثال: «ربات هر وقت علیرضا پیام داد بگو الس اوکی؟»"
        )

    saved_db = False
    if _ensure_pending_table():
        try:
            from bot.database_core import get_db_connection
            conn = get_db_connection()
            try:
                conn.execute("DELETE FROM group_pending_messages WHERE created_at < ?", (now - _PENDING_TTL,))
                conn.execute(
                    "INSERT INTO group_pending_messages(chat_id,target_norm,target_display,text,from_user_id,from_name,created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (int(chat_id), target_n, clean_target, clean_payload, int(from_user_id or 0), clean_from, now),
                )
                conn.execute(
                    "DELETE FROM group_pending_messages WHERE chat_id=? AND id NOT IN "
                    "(SELECT id FROM group_pending_messages WHERE chat_id=? ORDER BY id DESC LIMIT ?)",
                    (int(chat_id), int(chat_id), _PENDING_MAX_PER_CHAT),
                )
                conn.commit()
                saved_db = True
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("pending DB insert failed: %s", exc)

    if not saved_db:
        _clean_pending_ram()
        lst = _PENDING.setdefault(int(chat_id), [])
        lst.append(
            {
                "target_norm": target_n,
                "target_display": clean_target,
                "text": clean_payload,
                "from_user_id": int(from_user_id or 0),
                "from_name": clean_from,
                "created": now,
            }
        )
        if len(lst) > _PENDING_MAX_PER_CHAT:
            _PENDING[int(chat_id)] = lst[-_PENDING_MAX_PER_CHAT:]

    return (
        f"✅ ثبت شد.\n"
        f"وقتی <b>{_esc(clean_target)}</b> توی این گروه پیام بده، می‌گم:\n"
        f"«{_esc(clean_payload[:200])}»\n\n"
        f"<i>(حداکثر ۶ ساعت معتبر — از طرف {_esc(clean_from)})</i>"
    )


def _match_user_names(user) -> set[str]:
    names: set[str] = set()
    for attr in ("first_name", "last_name", "username", "full_name"):
        v = getattr(user, attr, None) or ""
        if v:
            names.add(_norm_name(v))
    fn = (getattr(user, "first_name", None) or "").strip()
    ln = (getattr(user, "last_name", None) or "").strip()
    if fn and ln:
        names.add(_norm_name(f"{fn} {ln}"))
    return names


def _is_target_match(target_norm: str, names: set[str]) -> bool:
    if not target_norm:
        return False
    for n in names:
        if not n:
            continue
        if target_norm == n or target_norm in n or n in target_norm:
            return True
        if len(target_norm) >= 3 and (n.startswith(target_norm) or target_norm.startswith(n)):
            return True
    return False


def pop_pending_for_user(chat_id: int, user) -> list:
    """اگر کاربری که الان پیام داده هدف پیام‌های معلق باشد، آن‌ها را برگردان و حذف کن."""
    if not user:
        return []
    names = _match_user_names(user)
    if not names:
        return []

    matched: list[dict] = []
    now = time.time()

    if _ensure_pending_table():
        try:
            from bot.database_core import get_db_connection
            conn = get_db_connection()
            try:
                conn.execute("DELETE FROM group_pending_messages WHERE created_at < ?", (now - _PENDING_TTL,))
                rows = conn.execute(
                    "SELECT id, target_norm, target_display, text, from_user_id, from_name, created_at "
                    "FROM group_pending_messages WHERE chat_id=? ORDER BY id ASC",
                    (int(chat_id),),
                ).fetchall()
                hit_ids = []
                for rid, tn, td, txt, fuid, fname, ts in rows:
                    if _is_target_match(tn, names):
                        hit_ids.append(rid)
                        matched.append(
                            {
                                "target_norm": tn,
                                "target_display": td,
                                "text": txt,
                                "from_user_id": fuid,
                                "from_name": fname,
                                "created": ts,
                            }
                        )
                if hit_ids:
                    placeholders = ",".join("?" for _ in hit_ids)
                    conn.execute(f"DELETE FROM group_pending_messages WHERE id IN ({placeholders})", hit_ids)
                conn.commit()
            finally:
                conn.close()
            if matched:
                return matched
        except Exception as exc:
            logger.warning("pending DB pop failed: %s", exc)

    _clean_pending_ram()
    items = _PENDING.get(int(chat_id)) or []
    remain = []
    for p in items:
        if _is_target_match(p.get("target_norm") or "", names):
            matched.append(p)
        else:
            remain.append(p)
    if remain:
        _PENDING[int(chat_id)] = remain
    else:
        _PENDING.pop(int(chat_id), None)
    return matched


def format_pending_delivery(pending_list: list) -> str:
    if not pending_list:
        return ""
    lines = []
    for p in pending_list:
        who = _esc(p.get("from_name") or "یکی")
        txt = _esc(p.get("text", ""))
        lines.append(f"📩 پیام از <b>{who}</b>:\n{txt}")
    return "\n\n".join(lines)


def build_capability_ai_hint(intent: str, meta: dict) -> str:
    if intent == "online_notify":
        return (
            "\n\n[واقعیت فنی] تلگرام به ربات وضعیت آنلاین/آفلاین نمی‌دهد. "
            "این را شفاف بگو و پیشنهاد جایگزین بده: ثبت پیام برای وقتی همان نفر در گروه پیام داد. "
            "هرگز نگوی که می‌توانی آنلاین بودن را چک کنی."
        )
    if intent == "send_to_user":
        return (
            "\n\n[واقعیت فنی] ربات می‌تواند داخل همین گروه پیام بفرستد، "
            "اما پیام خصوصی به کاربر دیگر فقط اگر خودش ربات را استارت کرده باشد ممکن است. "
            "پیشنهاد بده: پیام را الان در گروه بنویسی یا برای وقتی او پیام داد نگه داری. "
            "خشک و ربات‌مانند رد نکن؛ راهنمایی کن."
        )
    if intent == "fun_roleplay":
        return (
            "\n\n[لحن] این درخواست فان/نقش‌آفرینی گروهی است. "
            "با شوخی و مهربانی جواب بده، اسم مستعار را بپذیر یا بازی کن. "
            "رد خشک نکن مگر محتوای خطرناک یا مربوط به افراد زیر ۱۸ باشد."
        )
    if intent == "personal_info":
        return (
            "\n\n[حریم خصوصی] اطلاعات شخصی کاربران را نداری و نباید حدس بزنی. "
            "مودبانه بگو دسترسی نداری. اگر کاربر خودش چیزی گفته، فقط همان را تکرار نکن مگر لازم باشد."
        )
    return ""
