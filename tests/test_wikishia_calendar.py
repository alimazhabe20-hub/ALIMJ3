"""Regression tests for the WikiShia canonical Shia calendar dataset."""
from bot.utils.utils_events_wikishia import (
    WIKISHIA_EVENTS,
    WIKISHIA_SOURCE_URL,
    build_legacy_hijri_events,
    get_wikishia_event_details,
    get_wikishia_event_names,
)


def test_wikishia_calendar_covers_all_twelve_hijri_months():
    months = {int(key.split("-", 1)[0]) for key in WIKISHIA_EVENTS}
    assert months == set(range(1, 13))


def test_every_event_has_source_category_and_title():
    allowed = {"شادی", "عزا", "رخداد"}
    assert WIKISHIA_EVENTS
    for rows in WIKISHIA_EVENTS.values():
        for row in rows:
            assert row["type"] in allowed
            assert row["title"].strip()
            assert row["source"] == WIKISHIA_SOURCE_URL


def test_major_shia_dates_match_wikishia_index():
    assert get_wikishia_event_names(1, 9)[0].startswith("تاسوعا")
    assert any("عاشورا" in name for name in get_wikishia_event_names(1, 10))
    assert any("اربعین" in name for name in get_wikishia_event_names(2, 20))
    assert any("امام جعفر صادق" in name for name in get_wikishia_event_names(3, 17))
    assert any("بعثت" in name for name in get_wikishia_event_names(7, 27))
    assert any("شهادت امام علی" in name for name in get_wikishia_event_names(9, 21))
    assert any("عید غدیر" in name for name in get_wikishia_event_names(12, 18))


def test_alternative_historical_reports_are_preserved_on_both_dates():
    assert get_wikishia_event_names(1, 12)
    assert get_wikishia_event_names(1, 25)
    assert get_wikishia_event_names(2, 7)
    assert get_wikishia_event_names(2, 28)
    assert get_wikishia_event_names(5, 13)
    assert get_wikishia_event_names(6, 3)


def test_legacy_dictionary_shape_remains_compatible():
    legacy = build_legacy_hijri_events()
    assert isinstance(legacy["1-10"], list)
    assert legacy["1-10"] == get_wikishia_event_names(1, 10)


def test_details_keep_category_and_source_note():
    details = get_wikishia_event_details(1, 9)
    assert details[0]["type"] == "عزا"
    assert details[0]["source"] == WIKISHIA_SOURCE_URL
    assert details[0]["note"]
