"""The arrival channel on the turn event: a closed code, defaulted to unknown, never free text."""
import pytest
from pydantic import ValidationError

from modules.dalila_conversation.contract import ConverseRequest, DialogueState
from modules.dalila_conversation.tests.test_insight_events import (  # noqa: F401  (fixtures)
    at_area, fresh, named, seed, seen, turn, world_used,
)

TURN_EVENT = "dalila_conversation.turn_completed"
SEARCH_EVENT = "dalila_conversation.search_completed"


@pytest.mark.parametrize("channel", ["web", "widget", "mobile", "unknown"])
def test_code_is_emitted(seen, world_used, channel):
    seed(at_area())
    turn(text="5000", channel=channel)
    event, = named(seen, TURN_EVENT)
    assert event.payload["channel"] == channel


def test_default_is_unknown_for_an_old_client(seen, world_used):
    seed(at_area())
    turn(text="5000")
    event, = named(seen, TURN_EVENT)
    assert event.payload["channel"] == "unknown"


@pytest.mark.parametrize("raw", ["Web", "https://x.test/?utm=1", "desktop", ""])
def test_invalid_value_is_rejected(raw):
    with pytest.raises(ValidationError):
        ConverseRequest(device_id="d" * 16, choice="flow:restart", channel=raw)


def test_invalid_value_gives_422_over_http():
    from fastapi.testclient import TestClient

    from app.api import app
    response = TestClient(app).post("/dalila/conversation", json={
        "device_id": "d" * 16, "choice": "flow:restart", "channel": "https://x.test"})
    assert response.status_code == 422


def test_channel_is_not_on_the_search_events_and_no_free_text(seen, world_used):
    seed(at_area())
    turn(text="SENTINEL-CHANNEL-TEXT 5000", channel="web")
    for event in seen:
        assert "SENTINEL-CHANNEL-TEXT" not in repr(event.payload)
    search, = named(seen, SEARCH_EVENT)
    assert "channel" not in search.payload
