"""The privacy rule for the Dalila conversation events: only closed codes, catalogue ids and counts get through."""
from datetime import UTC, datetime
from typing import get_args

import pytest

from kernel.events import Event
from modules.dalila_conversation.contract import AREA_BANDS, INSIGHT_EVENTS, LANGUAGES, Outcome, Step
from modules.insights import projection
from modules.insights.contract import CAPTURED_EVENTS
from modules.insights.projection import project

REF = "a" * 63 + "1"
FP = "0123abcd"
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
SESSION = {"session_ref": REF, "session_key_fp": FP, "actor_kind": "user"}
TURN = {"step": "ranked", "outcome": "ranked", "language": "fr"} | SESSION
SEARCH = {"governorate_id": 10, "zone_code": 1, "area_band": "1000_4999", "outcome": "none_found",
          "candidates": 0, "sector": "sector_a"} | SESSION
PAYLOADS = {
    "dalila_conversation.turn_completed": TURN,
    "dalila_conversation.search_completed": SEARCH,
    "dalila_conversation.search_unmet": SEARCH,
    "dalila_conversation.turn_analysed": {"profile": "company", "intent": "browse_lots", "stage": "comparing",
                                          "sentiment": "neutral"} | SESSION,
}


def ev(name, payload, source="dalila_conversation"):
    return Event(name=name, payload=payload, source=source, at=AT, id="e1")


def test_every_dalila_event_is_captured():
    assert set(INSIGHT_EVENTS) <= set(CAPTURED_EVENTS)
    assert set(INSIGHT_EVENTS) == set(PAYLOADS)


def test_dalila_events_pass_allowlist():
    for name, payload in PAYLOADS.items():
        out = project(ev(name, payload))
        assert out is not None and out.module == "dalila_conversation"
        assert out.target_id is None and out.session_ref == REF and out.session_key_fp == FP
        assert out.actor_kind == "user"
        assert out.attrs == {key: value for key, value in payload.items() if key not in SESSION}


def test_text_key_dropped():
    out = project(ev("dalila_conversation.turn_completed", TURN | {"text": "MARKER typed by a visitor"}))
    assert "text" not in out.attrs and "MARKER" not in out.model_dump_json()


def test_other_identifying_keys_dropped():
    out = project(ev("dalila_conversation.search_completed", SEARCH | {
        "device_id": "device-0123456789ab", "conversation_id": "c" * 32, "conversation": "x"}))
    assert set(out.attrs) == {"governorate_id", "zone_code", "area_band", "outcome", "candidates", "sector"}
    dump = out.model_dump_json()
    assert "device-0123456789ab" not in dump and "c" * 32 not in dump


def test_requested_area_raw_number_dropped():
    out = project(ev("dalila_conversation.search_completed", SEARCH | {"requested_area": 4321, "area": 4321}))
    assert "requested_area" not in out.attrs and "area" not in out.attrs
    assert "4321" not in out.model_dump_json()
    # a raw number in the band field is not a band either
    wrong = project(ev("dalila_conversation.search_completed", SEARCH | {"area_band": 4321}))
    assert "area_band" not in wrong.attrs


def test_unknown_area_band_dropped():
    for bad in ("1000_5000", "huge", "", None):
        assert "area_band" not in project(ev("dalila_conversation.search_unmet", SEARCH | {"area_band": bad})).attrs
    for band in AREA_BANDS:
        assert project(ev("dalila_conversation.search_unmet", SEARCH | {"area_band": band})).attrs["area_band"] == band


def test_unknown_outcome_dropped():
    for name in PAYLOADS:
        out = project(ev(name, PAYLOADS[name] | {"outcome": "bogus"}))
        assert "outcome" not in out.attrs
    for outcome in get_args(Outcome):
        assert project(ev("dalila_conversation.turn_completed", TURN | {"outcome": outcome})).attrs["outcome"] == outcome


def test_unknown_step_and_language_dropped():
    out = project(ev("dalila_conversation.turn_completed", TURN | {"step": "payment", "language": "ja"}))
    assert "step" not in out.attrs and "language" not in out.attrs
    for step in get_args(Step):
        assert project(ev("dalila_conversation.turn_completed", TURN | {"step": step})).attrs["step"] == step
    for lang in LANGUAGES:
        assert project(ev("dalila_conversation.turn_completed", TURN | {"language": lang})).attrs["language"] == lang


def test_ids_must_be_integers():
    out = project(ev("dalila_conversation.search_completed", SEARCH | {
        "governorate_id": "10", "zone_code": True, "candidates": 10**9 + 1}))
    assert not {"governorate_id", "zone_code", "candidates"} & set(out.attrs)
    assert project(ev("dalila_conversation.search_completed", SEARCH | {"zone_code": None})).attrs.keys() \
        == {"governorate_id", "area_band", "outcome", "candidates", "sector"}


def test_wrong_source_rejected():
    for name in PAYLOADS:
        assert project(ev(name, PAYLOADS[name], source="proc_contracts")) is None
        assert project(ev(name, PAYLOADS[name], source="insights")) is None


def test_without_session_keys_the_event_is_kept_without_reference():
    out = project(ev("dalila_conversation.turn_completed", {"step": "area", "outcome": "question",
                                                           "language": "ar", "session_ref": None,
                                                           "session_key_fp": None, "actor_kind": "user"}))
    assert out.session_ref is None and out.session_key_fp is None and out.actor_kind == "user"


def test_dimensions_subset_of_allowlist():
    for name in INSIGHT_EVENTS:
        assert set(projection.DIMENSIONS[name]) <= set(projection.ALLOWLIST[name][2])


def test_dimensions_are_the_planned_ones():
    assert projection.DIMENSIONS["dalila_conversation.turn_completed"] == ("step", "outcome", "language", "channel")
    assert projection.DIMENSIONS["dalila_conversation.search_completed"] == (
        "governorate_id", "zone_code", "area_band", "outcome", "sector")
    assert projection.DIMENSIONS["dalila_conversation.search_unmet"] == (
        "governorate_id", "zone_code", "area_band", "outcome")
    # candidates is a count to read, not a group: a group per count would be a rare, identifying value
    assert all("candidates" not in projection.DIMENSIONS[name] for name in INSIGHT_EVENTS)


def test_no_dalila_allowlist_holds_free_text_or_raw_area():
    for name in INSIGHT_EVENTS:
        target_field, target_kind, attrs = projection.ALLOWLIST[name]
        assert target_field is None and target_kind is None
        assert not {"text", "requested_area", "area", "device_id", "conversation_id"} & set(attrs)


def test_english_german_and_turkish_are_kept_in_the_attributes():
    for lang in ("en", "de", "tr"):
        out = project(ev("dalila_conversation.turn_completed", TURN | {"language": lang}))
        assert out.attrs["language"] == lang


@pytest.mark.parametrize("channel", ["web", "widget", "mobile", "unknown"])
def test_listed_channel_codes_are_kept(channel):
    out = project(ev("dalila_conversation.turn_completed", TURN | {"channel": channel}))
    assert out.attrs["channel"] == channel


@pytest.mark.parametrize("raw", ["https://example.org/?utm_source=x", "Web", "desktop", "", "web ", 3, None, True])
def test_any_non_listed_channel_is_dropped(raw):
    out = project(ev("dalila_conversation.turn_completed", TURN | {"channel": raw}))
    assert "channel" not in out.attrs


def test_channel_set_equals_the_emitter_set():
    from typing import get_args

    from modules.dalila_conversation.contract import Channel
    from modules.insights.contract import ChannelCode
    assert get_args(Channel) == get_args(ChannelCode)


@pytest.mark.parametrize("raw", ["sector a", "Sector_A", "", "a" * 65, 3, None, "é"])
def test_sector_with_space_or_uppercase_dropped(raw):
    out = project(ev("dalila_conversation.search_completed", SEARCH | {"sector": raw}))
    assert "sector" not in out.attrs


@pytest.mark.parametrize("code", ["sector_a", "other", "not_asked"])
def test_sector_codes_are_kept(code):
    assert project(ev("dalila_conversation.search_completed", SEARCH | {"sector": code})).attrs["sector"] == code


def test_visible_never_returns_sector_rows():
    from datetime import date

    from modules.insights.contract import BreakdownRow
    rows = [BreakdownRow(day=date(2026, 11, 20), event_name="dalila_conversation.search_completed",
                         dimension="sector", value="sector_a", n_events=500, n_sessions=500),
            BreakdownRow(day=date(2026, 11, 20), event_name="dalila_conversation.search_completed",
                         dimension="zone_code", value="1", n_events=5, n_sessions=5)]
    assert [r.dimension for r in projection.visible(rows)] == ["zone_code"]
    assert projection.visible(rows[:1], min_sessions=1) == []
