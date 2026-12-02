"""The privacy rule for `dalila_conversation.turn_analysed`: four closed codes and the session reference, nothing else."""
from datetime import UTC, datetime

import pytest

from kernel.events import Event
from modules.dalila_conversation import contract as dalila
from modules.insights.contract import CAPTURED_EVENTS
from modules.insights.projection import DIMENSIONS, project

NAME = "dalila_conversation.turn_analysed"
REF = "b" * 63 + "2"
SESSION = {"session_ref": REF, "session_key_fp": "0123abcd", "actor_kind": "user"}
PAYLOAD = {"profile": "company", "intent": "browse_lots", "stage": "comparing", "sentiment": "neutral"} | SESSION
AT = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
CODES = {"profile": dalila.ANALYSIS_PROFILE_CODES, "intent": dalila.ANALYSIS_INTENT_CODES,
         "stage": dalila.ANALYSIS_STAGE_CODES, "sentiment": dalila.ANALYSIS_SENTIMENT_CODES}


def ev(payload, source="dalila_conversation"):
    return Event(name=NAME, payload=payload, source=source, at=AT, id="e1")


def test_known_codes_kept():
    for dimension, codes in CODES.items():
        for code in codes:
            assert project(ev(PAYLOAD | {dimension: code})).attrs[dimension] == code
    out = project(ev(PAYLOAD))
    assert out.attrs == {key: PAYLOAD[key] for key in CODES} and out.session_ref == REF and out.target_id is None


@pytest.mark.parametrize("dimension", list(CODES))
def test_unknown_code_dropped(dimension):
    for bad in ("not_a_code", "", None, 3, "Individual"):
        out = project(ev(PAYLOAD | {dimension: bad}))
        assert dimension not in out.attrs and len(out.attrs) == 3


def test_extra_keys_text_and_conversation_id_dropped():
    out = project(ev(PAYLOAD | {"text": "MARKER typed by a visitor", "conversation_id": "c" * 32,
                                "redacted_text": "MARKER", "device_id": "device-0123456789ab"}))
    assert set(out.attrs) == set(CODES)
    assert "MARKER" not in repr(out) and "c" * 32 not in repr(out) and "device-0123456789ab" not in repr(out)


def test_wrong_source_rejected():
    assert project(ev(PAYLOAD, source="proc_contracts")) is None


def test_captured_events_contains_turn_analysed():
    assert NAME in CAPTURED_EVENTS
    assert NAME in dalila.INSIGHT_EVENTS
    assert DIMENSIONS[NAME] == ("profile", "intent", "stage", "sentiment")
