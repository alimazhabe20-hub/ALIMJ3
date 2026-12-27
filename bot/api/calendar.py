"""Calendar helpers with Tehran/Baghdad local-day handling and live Hijri API.

Official Iranian Hijri calendar is the single source of truth for country=Iran.
When the live API is unreachable, a learned day-offset (from the last successful
API response) is applied on top of the algorithmic converter so the bot stays
aligned with the official Iranian table without any manual date edits.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import jdatetime
import pytz
import requests
from hijri_converter import Gregorian

from bot.utils.utils_events import shamsi_events, hijri_events, get_wikishia_event_details

logger = logging.getLogger(__name__)

HIJRI_API = "https://theshia.org/api/v1/hijri"

# Optional secondary source (same schema family). Empty = disabled.
HIJRI_API_FALLBACKS: list[str] = []

# The bot currently exposes Iran/Iraq as selectable countries.
# The API has an official Iran calendar and a global moonsighting mode;
# for Iraq we deliberately use moonsighting rather than pretending there
# is an Iraq-specific official table in this API.
COUNTRY_TIMEZONES = {
    "Iran": "Asia/Tehran",
    "ایران": "Asia/Tehran",
    "Iraq": "Asia/Baghdad",
    "عراق": "Asia/Baghdad",
}

HIJRI_MONTHS_FA = {
    1: "محرم", 2: "صفر", 3: "ربیع‌الاول", 4: "ربیع‌الثانی",
    5: "جمادی‌الاول", 6: "جمادی‌الثانی", 7: "رجب", 8: "شعبان",
    9: "رمضان", 10: "شوال", 11: "ذی‌قعده", 12: "ذی‌الحجه",
}

# Persistent adaptive-offset state (auto-learned, no manual edits).
_STATE_LOCK = threading.Lock()
_STATE_PATH = Path(__file__).resolve().parents[2] / "data" / "hijri_iran_offset.json"
_DEFAULT_STATE = {
    "day_offset": 0,          # official = converter + day_offset  (often -1)
    "learned_from": None,     # ISO date of last successful API sample
    "updated_at": None,       # ISO timestamp
    "sample_api": None,       # last official Y-M-D
    "sample_converter": None, # last converter Y-M-D
}


def get_country_timezone(country: str | None = None) -> str:
    return COUNTRY_TIMEZONES.get(str(country or "Iran").strip(), "Asia/Tehran")


def get_hijri_calendar(country: str | None = None) -> str:
    """Select the API reckoning appropriate to the configured country."""
    value = str(country or "Iran").strip().lower()
    if value in {"iraq", "عراق"}:
        return "moonsighting"
    return "iran"


def get_today_local(country: str | None = None) -> jdatetime.date:
    tz = pytz.timezone(get_country_timezone(country))
    now = datetime.now(tz)
    return jdatetime.datetime.fromgregorian(datetime=now).date()


def get_today_tehran():
    """Backward-compatible helper used by older handlers."""
    return get_today_local("Iran")


def _load_offset_state() -> dict[str, Any]:
    try:
        if _STATE_PATH.exists():
            data = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged = dict(_DEFAULT_STATE)
                merged.update(data)
                return merged
    except Exception as exc:
        logger.debug("hijri offset state load failed: %s", exc)
    return dict(_DEFAULT_STATE)


def _save_offset_state(state: dict[str, Any]) -> None:
    try:
        _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_STATE_PATH)
    except Exception as exc:
        logger.debug("hijri offset state save failed: %s", exc)


def _converter_ymd(g_date: date) -> tuple[int, int, int]:
    h = Gregorian(g_date.year, g_date.month, g_date.day).to_hijri()
    return int(h.year), int(h.month), int(h.day)


def _apply_day_offset(year: int, month: int, day: int, offset: int) -> tuple[int, int, int]:
    """Shift a Hijri Y-M-D by `offset` days using the algorithmic converter as carrier."""
    if not offset:
        return year, month, day
    try:
        from hijri_converter import Hijri
        base = Hijri(year, month, day)
        g = base.to_gregorian()
        g2 = date(g.year, g.month, g.day) + timedelta(days=offset)
        y, m, d = _converter_ymd(g2)
        return y, m, d
    except Exception:
        day2 = day + offset
        if day2 < 1:
            month -= 1
            if month < 1:
                month = 12
                year -= 1
            day2 = 29 + day2
        elif day2 > 30:
            day2 -= 30
            month += 1
            if month > 12:
                month = 1
                year += 1
        return year, month, max(1, day2)


def _learn_offset_from_api(g_date: date, api_y: int, api_m: int, api_d: int) -> None:
    """Update persistent day_offset so offline fallback tracks official Iran calendar."""
    try:
        cy, cm, cd = _converter_ymd(g_date)
        if cy == api_y and cm == api_m:
            offset = api_d - cd
        else:
            from hijri_converter import Hijri
            g_api = Hijri(api_y, api_m, api_d).to_gregorian()
            g_conv = Hijri(cy, cm, cd).to_gregorian()
            offset = (
                date(g_api.year, g_api.month, g_api.day)
                - date(g_conv.year, g_conv.month, g_conv.day)
            ).days

        with _STATE_LOCK:
            state = _load_offset_state()
            state["day_offset"] = int(offset)
            state["learned_from"] = g_date.isoformat()
            state["updated_at"] = datetime.utcnow().isoformat(timespec="seconds") + "Z"
            state["sample_api"] = f"{api_y}-{api_m:02d}-{api_d:02d}"
            state["sample_converter"] = f"{cy}-{cm:02d}-{cd:02d}"
            _save_offset_state(state)
            _fetch_hijri.cache_clear()
        logger.info(
            "hijri Iran offset learned: %s (api=%s converter=%s date=%s)",
            offset, state["sample_api"], state["sample_converter"], g_date.isoformat(),
        )
    except Exception as exc:
        logger.debug("hijri offset learn failed: %s", exc)


@lru_cache(maxsize=512)
def _fetch_hijri(gregorian_iso: str, calendar: str) -> dict[str, Any] | None:
    urls = [HIJRI_API] + list(HIJRI_API_FALLBACKS)
    last_error: Exception | None = None
    for url in urls:
        try:
            response = requests.get(
                url,
                params={"date": gregorian_iso, "calendar": calendar},
                timeout=(2.5, 5.0),
                headers={"User-Agent": "RoozeZiba/Calendar"},
            )
            response.raise_for_status()
            data = response.json()
            hijri = data.get("hijri") or {}
            if not all(k in hijri for k in ("year", "month", "day")):
                continue
            return data
        except Exception as exc:
            last_error = exc
            continue
    if last_error:
        logger.warning("hijri API failed for %s/%s: %s", gregorian_iso, calendar, last_error)
    return None


def _fallback_hijri(g_date: date, prefer_iran_offset: bool = True) -> dict[str, Any]:
    """Algorithmic converter, optionally shifted by the last learned Iran official offset."""
    cy, cm, cd = _converter_ymd(g_date)
    source = "hijri_converter"
    calendar = "fallback"

    if prefer_iran_offset:
        with _STATE_LOCK:
            state = _load_offset_state()
            offset = int(state.get("day_offset") or 0)
        if offset:
            cy, cm, cd = _apply_day_offset(cy, cm, cd, offset)
            source = "hijri_converter+iran_offset"
            calendar = "fallback_iran_aligned"

    name = HIJRI_MONTHS_FA.get(cm, "نامشخص")
    return {
        "day": cd,
        "month": cm,
        "month_name": name,
        "year": cy,
        "full": f"{cd} {name} {cy}",
        "calendar": calendar,
        "source": source,
    }


def get_hijri_date(g_date, country: str | None = None):
    """Convert a Gregorian date using the selected country's calendar basis.

    Iran -> official Iranian reckoning (live API, then adaptive offline offset).
    Iraq -> global moonsighting mode.
    """
    try:
        if hasattr(g_date, "date") and not isinstance(g_date, date):
            g_date = g_date.date()
        g_date = date(int(g_date.year), int(g_date.month), int(g_date.day))
        calendar = get_hijri_calendar(country)
        prefer_iran = calendar == "iran"

        data = _fetch_hijri(g_date.isoformat(), calendar)
        if data:
            h = data["hijri"]
            month = int(h["month"])
            day = int(h["day"])
            year = int(h["year"])
            name = (data.get("monthName") or {}).get("fa") or HIJRI_MONTHS_FA.get(month, "نامشخص")
            if prefer_iran:
                _learn_offset_from_api(g_date, year, month, day)
            return {
                "day": day,
                "month": month,
                "month_name": name,
                "year": year,
                "full": f"{day} {name} {year}",
                "calendar": data.get("calendarUsed", calendar),
                "source": data.get("source", "api"),
            }

        return _fallback_hijri(g_date, prefer_iran_offset=prefer_iran)
    except Exception as exc:
        logger.warning("get_hijri_date error: %s", exc)
        try:
            return _fallback_hijri(
                date(int(g_date.year), int(g_date.month), int(g_date.day)),
                prefer_iran_offset=(get_hijri_calendar(country) == "iran"),
            )
        except Exception:
            return {
                "day": 0, "month": 0, "month_name": "نامشخص", "year": 0,
                "full": "نامشخص", "calendar": "error", "source": "error",
            }


def get_shamsi_events(year, month, day):
    key = f"{month}-{day}"
    return shamsi_events.get(key, ["هیچ مناسبت خاصی ثبت نشده است."])


def get_hijri_events(hijri_month, hijri_day):
    """نام مناسبت‌های شیعه؛ داده‌ها دقیقاً از فهرست ویکی شیعه می‌آیند."""
    try:
        return [row["title"] for row in get_wikishia_event_details(hijri_month, hijri_day)]
    except Exception:
        return []


def get_hijri_event_details(hijri_month, hijri_day):
    """جزئیات مناسبت شامل نوع، عنوان و یادداشت منبع ویکی شیعه."""
    try:
        return get_wikishia_event_details(hijri_month, hijri_day)
    except Exception:
        return []
