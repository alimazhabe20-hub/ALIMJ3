"""Price alert management and background checker."""
from __future__ import annotations

from typing import Any

try:
    from bot.logger import logger
except Exception:
    import logging
    logger = logging.getLogger("rooze_ziba")


def _create_alert(user_id: int, query: str, target: int, direction: str = "below") -> str:
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS shopping_price_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                query TEXT NOT NULL,
                target INTEGER NOT NULL,
                direction TEXT NOT NULL DEFAULT 'below',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                last_price INTEGER,
                last_checked TEXT,
                triggered_at TEXT
            )
            """
        )
        cur = c.execute(
            "INSERT INTO shopping_price_alerts(user_id,query,target,direction) VALUES(?,?,?,?)",
            (int(user_id), query[:300], int(target), direction),
        )
        conn.commit()
        aid = cur.lastrowid
        conn.close()
        return (
            f"🔔 هشدار قیمت #{aid} ثبت شد.\n"
            f"اگر «{query}» به {target:,} تومان یا کمتر برسد، بهت پیام می‌دهم."
        )
    except Exception as exc:
        return f"ثبت هشدار ناموفق بود: {exc}"



def create_shopping_price_alert(user_id: int, query: str, target: int) -> str:
    if not user_id or not query or int(target or 0) <= 0:
        return "نام محصول، کاربر و قیمت هدف لازم است."
    return _create_alert(user_id, _clean_query(query), int(target), "below")



def list_shopping_price_alerts(user_id: int) -> str:
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        rows = conn.execute(
            "SELECT id,query,target,active,created_at,last_price "
            "FROM shopping_price_alerts WHERE user_id=? ORDER BY id DESC",
            (int(user_id),),
        ).fetchall()
        conn.close()
        if not rows:
            return "🔔 هشدار خرید فعالی نداری."
        lines = ["🔔 هشدارهای قیمت خرید:"]
        for r in rows:
            lines.append(
                f"#{r[0]} | {'فعال' if r[3] else 'غیرفعال'} | {r[1]} | "
                f"هدف {int(r[2]):,} تومان"
            )
        return "\n".join(lines)
    except Exception as exc:
        return f"هشدارها در دسترس نیستند: {exc}"



def cancel_shopping_price_alert(user_id: int, alert_id: int) -> str:
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        cur = conn.execute(
            "UPDATE shopping_price_alerts SET active=0 WHERE id=? AND user_id=?",
            (int(alert_id), int(user_id)),
        )
        conn.commit()
        conn.close()
        return "✅ هشدار غیرفعال شد." if cur.rowcount else "هشدار پیدا نشد."
    except Exception as exc:
        return f"لغو هشدار ناموفق بود: {exc}"



async def check_shopping_price_alerts(context) -> None:
    """Low-frequency background check for user shopping alerts."""
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        rows = conn.execute(
            "SELECT id,user_id,query,target,direction FROM shopping_price_alerts "
            "WHERE active=1 ORDER BY id LIMIT 25"
        ).fetchall()
        conn.close()
        for aid, uid, q, target, direction in rows:
            try:
                result = await search_shopping(q, max_results=3, user_id=int(uid))
                prices = [
                    int(x)
                    for x in re.findall(r"(?:💰\s*|🏆[^\n]*?\*\*)\s*([0-9,]+)", result)
                    if x
                ]
                if not prices:
                    continue
                value = min(prices)
                conn = get_db_connection()
                conn.execute(
                    "UPDATE shopping_price_alerts SET last_price=?, last_checked=CURRENT_TIMESTAMP "
                    "WHERE id=?",
                    (value, aid),
                )
                conn.commit()
                conn.close()
                hit = (value <= int(target)) if direction == "below" else (value >= int(target))
                if hit:
                    conn = get_db_connection()
                    conn.execute(
                        "UPDATE shopping_price_alerts SET active=0, triggered_at=CURRENT_TIMESTAMP "
                        "WHERE id=?",
                        (aid,),
                    )
                    conn.commit()
                    conn.close()
                    await context.bot.send_message(
                        chat_id=int(uid),
                        text=(
                            f"🔔 هشدار قیمت\n\n«{q}»\n"
                            f"قیمت مشاهده‌شده: {value:,} تومان\n"
                            f"هدف: {int(target):,} تومان\n\n"
                            "برای بررسی دوباره، جستجوی خرید را اجرا کن."
                        ),
                    )
            except Exception as exc:
                logger.debug("shopping alert %s failed: %s", aid, exc)
    except Exception as exc:
        logger.debug("shopping alerts job failed: %s", exc)


# ---- provider facades (implementations live in providers/) ----


def _clean_query(text: str) -> str:
    from bot.features.shopping.shared import _clean_query as _impl
    return _impl(text)
