"""proc_conversation store and turn lifecycle, on the in-memory store with an injected clock."""
import logging
import re

import pytest
from pydantic import ValidationError

from modules.proc_conversation import service
from modules.proc_conversation.contract import CONVERSATION_ID_PATTERN, ConversationState, Turn
from modules.proc_conversation.settings import ConversationSettings, get_conversation_settings
from modules.proc_conversation.store import MemoryConversationStore

OWNER = "user-1"
OTHER_ID = "A" * 22


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    clock = Clock()
    service._memory_store = MemoryConversationStore(clock)
    return clock


def _state(**kw) -> ConversationState:
    return ConversationState(**{"tender": 12, "lot": 2, **kw})


def test_new_conversation_gets_a_fresh_id_and_empty_state(clock):
    first = service.begin("briefing", OWNER, None)
    second = service.begin("briefing", OWNER, None)
    assert re.fullmatch(CONVERSATION_ID_PATTERN, first.conversation_id)
    assert first.state == ConversationState() and first.continued is False
    assert first.conversation_id != second.conversation_id


def test_saved_state_is_found_again(clock):
    turn = service.begin("legal", OWNER, None)
    state = _state(sections=("tender", "procedure"), nature="works", category="works", language="ar")
    service.save("legal", OWNER, turn.conversation_id, state)
    again = service.begin("legal", OWNER, turn.conversation_id)
    assert again == Turn(conversation_id=turn.conversation_id, state=state, continued=True)


def test_unknown_id_is_never_echoed(clock):
    turn = service.begin("briefing", OWNER, OTHER_ID)
    assert turn.conversation_id != OTHER_ID
    assert turn.continued is False and turn.state == ConversationState()
    # a malformed id (colon, bad length) is never echoed either
    for bad in ("a:" + "b" * 20, "short", "x" * 23, ""):
        turn = service.begin("briefing", OWNER, bad)
        assert turn.conversation_id != bad and turn.continued is False
    # nor is an id saved by an invalid owner
    service.save("briefing", "bad:owner", OTHER_ID, _state())
    assert service.begin("briefing", "bad:owner", OTHER_ID).continued is False


def test_owner_and_assistant_are_part_of_the_key(clock):
    turn = service.begin("briefing", OWNER, None)
    service.save("briefing", OWNER, turn.conversation_id, _state())
    mine = service.begin("briefing", OWNER, turn.conversation_id)
    assert mine.continued is True and mine.state.tender == 12
    other_user = service.begin("briefing", "user-2", turn.conversation_id)
    other_assistant = service.begin("legal", OWNER, turn.conversation_id)
    for foreign in (other_user, other_assistant):
        assert foreign.continued is False and foreign.state == ConversationState()
        assert foreign.conversation_id != turn.conversation_id
    # the other user's save under the same id does not touch the first one
    service.save("briefing", "user-2", turn.conversation_id, _state(tender=99))
    assert service.begin("briefing", OWNER, turn.conversation_id).state.tender == 12
    assert service.begin("briefing", "user-2", turn.conversation_id).state.tender == 99
    # a forget by another user or assistant leaves the conversation alone
    service.forget("briefing", "user-3", turn.conversation_id)
    service.forget("legal", OWNER, turn.conversation_id)
    assert service.begin("briefing", OWNER, turn.conversation_id).continued is True


def test_state_expires_after_ttl_of_inactivity(clock):
    ttl = get_conversation_settings().ttl_minutes * 60
    turn = service.begin("briefing", OWNER, None)
    cid = turn.conversation_id
    service.save("briefing", OWNER, cid, _state())
    clock.now += ttl - 1
    assert service.begin("briefing", OWNER, cid).continued is True
    service.save("briefing", OWNER, cid, _state())  # restarts the count
    clock.now += ttl - 1
    assert service.begin("briefing", OWNER, cid).continued is True
    clock.now += 1
    gone = service.begin("briefing", OWNER, cid)
    assert gone.continued is False and gone.conversation_id != cid


def test_forget_empties_the_conversation(clock):
    turn = service.begin("legal", OWNER, None)
    service.save("legal", OWNER, turn.conversation_id, _state())
    service.forget("legal", OWNER, turn.conversation_id)
    assert service.begin("legal", OWNER, turn.conversation_id).continued is False
    service.forget("legal", OWNER, turn.conversation_id)  # forgetting twice is harmless


@pytest.mark.parametrize("raw", ["not json", '{"tender": "12"}', '{"price": 5000}', '{"tender": 0}',
                                 '{"lot": 3}', "[]", ""])
def test_unparseable_stored_value_starts_empty(clock, raw):
    cid = "B" * 22
    service.store().put(service.key("briefing", OWNER, cid), raw, 60)
    turn = service.begin("briefing", OWNER, cid)
    assert turn.continued is False and turn.state == ConversationState()
    assert turn.conversation_id != cid


class _Failing:
    def get(self, key):
        raise ConnectionError("boom")

    def put(self, key, value, ttl_s):
        raise TimeoutError("boom")

    def delete(self, key):
        raise ConnectionError("boom")


def test_failing_store_starts_empty_and_swallows_writes(monkeypatch, caplog):
    monkeypatch.setattr(service, "store", lambda: _Failing())
    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        turn = service.begin("briefing", OWNER, OTHER_ID)
        service.save("briefing", OWNER, turn.conversation_id, _state())
        service.forget("briefing", OWNER, turn.conversation_id)
    assert turn.continued is False and turn.state == ConversationState()
    assert turn.conversation_id != OTHER_ID
    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(messages) == 3
    assert any("ConnectionError" in m for m in messages) and any("TimeoutError" in m for m in messages)


def test_logs_hold_no_reference(monkeypatch, caplog):
    monkeypatch.setattr(service, "store", lambda: _Failing())
    cid = "Zq9_-Zq9_-Zq9_-Zq9_-Zq"
    owner = "owner-secret-77"
    with caplog.at_level(logging.DEBUG):
        service.begin("legal", owner, cid)
        service.save("legal", owner, cid, _state(tender=4321, article="50"))
        service.forget("legal", owner, cid)
    text = " ".join(r.getMessage() + str(r.args) for r in caplog.records)
    for secret in (cid, owner, "4321", "legal:", "afi:conversation"):
        assert secret not in text
    assert text  # the failures were logged, as outcomes only


def test_unreadable_stored_value_log_holds_no_value(clock, caplog):
    cid = "C" * 22
    service.store().put(service.key("legal", OWNER, cid), '{"price": 987654}', 60)
    with caplog.at_level(logging.DEBUG):
        service.begin("legal", OWNER, cid)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert text and "987654" not in text and cid not in text


def test_ttl_setting_bounds():
    for bad in (0, 1441):
        with pytest.raises(ValidationError):
            ConversationSettings(ttl_minutes=bad)
    assert ConversationSettings(ttl_minutes=1).ttl_minutes == 1
    assert ConversationSettings(ttl_minutes=1440).ttl_minutes == 1440


@pytest.mark.parametrize("owner, cid", [
    ("bad:owner", OTHER_ID), ("", OTHER_ID), ("o" * 65, OTHER_ID),
    (OWNER, "a:" + "b" * 20), (OWNER, "short"), (OWNER, "x" * 23), (OWNER, ""),
])
def test_save_and_forget_refuse_malformed_ids(clock, owner, cid):
    """Malformed ids: save writes nothing, forget deletes nothing, neither raises (plan: a refused key is a no-op)."""
    writes, deletes = [], []
    real = service.store()
    real_put, real_delete = real.put, real.delete
    real.put = lambda *a, **k: (writes.append(a), real_put(*a, **k))[1]
    real.delete = lambda *a, **k: (deletes.append(a), real_delete(*a, **k))[1]
    survivor = service.begin("legal", OWNER, None)
    service.save("legal", OWNER, survivor.conversation_id, _state())
    writes.clear()
    service.save("legal", owner, cid, _state())
    service.forget("legal", owner, cid)
    assert writes == [] and deletes == []
    assert service.begin("legal", OWNER, survivor.conversation_id).continued is True
