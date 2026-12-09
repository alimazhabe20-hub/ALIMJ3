"""Price history storage and summaries for shopping."""
from __future__ import annotations

import hashlib
import re
from typing import Any

try:
    from bot.logger import logger
except Exception:
    import logging
    logger = logging.getLogger("rooze_ziba")


def _save_history_rows(rows: list[dict]) -> None:
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        c = conn.cursor()
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS shopping_price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_key TEXT,
                title TEXT,
                source TEXT,
                url TEXT,
                price INTEGER,
                captured_at TEXT DEFAULT (datetime('now'))
            )
            """
        )
        for x in rows:
            if not x.get("price") or not x.get("_verified_direct"):
                continue
            key = hashlib.sha1(
                re.sub(r"\s+", " ", str(x.get("title") or "").lower()).encode(
                    "utf-8", "ignore"
                )
            ).hexdigest()[:24]
            c.execute(
                "INSERT INTO shopping_price_history(product_key,title,source,url,price) "
                "VALUES(?,?,?,?,?)",
                (
                    key,
                    str(x.get("title") or "")[:220],
                    str(x.get("source") or "")[:80],
                    str(x.get("url") or "")[:1000],
                    int(x["price"]),
                ),
            )
        conn.commit()
        conn.close()
    except Exception as exc:
        logger.debug("shopping history save failed: %s", exc)



def _history_summary(query: str, days: int = 30) -> tuple[str, dict]:
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        rows = conn.execute(
            "SELECT title,source,price,captured_at,url FROM shopping_price_history "
            "WHERE captured_at >= datetime('now', ?) ORDER BY id DESC LIMIT 5000",
            (f"-{max(1, int(days))} days",),
        ).fetchall()
        conn.close()
        intent = _shopping_intent(query)
        budget = _budget(query)
        target_model_tokens = set(_shopping_model_key(_clean_query(query)).split())
        matched = []
        for r in rows:
            title = str(r[0] or "")
            price = int(r[2] or 0)
            if not _shopping_product_match({"title": title, "snippet": ""}, query, intent):
                continue
            if budget and (not price or price > budget):
                continue
            if target_model_tokens:
                tt = set(_shopping_model_key(title).split())
                if len(target_model_tokens & tt) < max(1, min(2, len(target_model_tokens))):
                    continue
            matched.append(r)
        prices = [int(r[2]) for r in matched if r[2]]
        if not prices:
            return "", {}
        stats = {
            "min": min(prices),
            "max": max(prices),
            "avg": int(sum(prices) / len(prices)),
            "count": len(prices),
        }
        return (
            f"📈 تاریخچه مرتبط: کمینه {stats['min']:,} | بیشینه {stats['max']:,} | "
            f"میانگین {stats['avg']:,} تومان در {days} روز اخیر",
            stats,
        )
    except Exception:
        return "", {}



def shopping_price_history(query: str = "", days: int = 30, user_id: int = 0) -> str:
    query = str(query or "").strip()
    if not query:
        return "نام محصول برای تاریخچه قیمت مشخص نیست."
    try:
        from bot.database import get_db_connection

        conn = get_db_connection()
        rows = conn.execute(
            "SELECT title,source,price,captured_at,url FROM shopping_price_history "
            "WHERE captured_at >= datetime('now', ?) ORDER BY id DESC LIMIT 3000",
            (f"-{max(1, int(days))} days",),
        ).fetchall()
        conn.close()
        qt = _tokens(query)
        matched = (
            [r for r in rows if len(qt & _tokens(r[0])) >= max(1, len(qt) // 2)]
            if qt
            else []
        )
        if not matched:
            return f"برای «{query}» هنوز تاریخچه قیمت کافی ثبت نشده است."
        prices = [int(r[2]) for r in matched if r[2]]
        lines = [
            f"📈 **تاریخچه قیمت — {query}**",
            f"🗓 بازه: {days} روز | مشاهدات: {len(prices)}",
        ]
        if prices:
            lines.append(
                f"💰 کمینه: {min(prices):,} | بیشینه: {max(prices):,} | "
                f"میانگین: {sum(prices) // len(prices):,} تومان"
            )
            if len(prices) >= 2:
                change = prices[0] - prices[-1]
                pct = (change / prices[-1] * 100) if prices[-1] else 0
                lines.append(f"📊 تغییر مشاهده‌شده: {change:+,} تومان ({pct:+.1f}%)")
        for r in matched[:10]:
            lines.append(f"• {r[3]} | {r[1]} | {int(r[2]):,} تومان")
        return "\n".join(lines)
    except Exception as exc:
        return f"تاریخچه قیمت در دسترس نیست: {exc}"




def _clean_query(text: str) -> str:
    from bot.features.shopping.shared import _clean_query as _impl
    return _impl(text)

def _tokens(text: str):
    from bot.features.shopping.shared import _tokens as _impl
    return _impl(text)

def _shopping_model_key(title: str) -> str:
    from bot.features.shopping.shared import _shopping_model_key as _impl
    return _impl(title)
