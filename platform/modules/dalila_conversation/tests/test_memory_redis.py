"""`dalila_conversation` memory over a live Redis. Keys are deleted one by one; the configured prefix is used."""
import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available
from modules.dalila_conversation import memory
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_conversation.store import RedisDialogueStore

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(not redis_available(), reason="Redis unreachable"),
]

DEVICE = "device-redis-0123456"
CONVERSATION = "0123456789abcdef0123456789abcdef"


def _raw() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True)


def test_round_trip_through_redis(monkeypatch):
    raw = _raw()
    store = RedisDialogueStore(get_settings().redis_url, timeout_s=0.5)
    monkeypatch.setattr(memory, "store", lambda: store)
    key = f"afi:dalila_conversation:v1:{DEVICE}:{CONVERSATION}"
    try:
        state = DialogueState(step="zone", governorate_id=10, language="ar", script="arabic")
        memory.save(DEVICE, CONVERSATION, state)
        assert raw.get(key) == state.model_dump_json()
        assert memory.begin(DEVICE, CONVERSATION) == (state, CONVERSATION)
        assert memory.begin("device-redis-other", CONVERSATION)[0] == DialogueState()
        memory.forget(DEVICE, CONVERSATION)
        assert raw.exists(key) == 0
    finally:
        raw.delete(key)
        raw.close()


def test_the_ttl_is_the_configured_idle_time(monkeypatch):
    raw = _raw()
    store = RedisDialogueStore(get_settings().redis_url, timeout_s=0.5)
    monkeypatch.setattr(memory, "store", lambda: store)
    key = f"afi:dalila_conversation:v1:{DEVICE}:{CONVERSATION}"
    try:
        memory.save(DEVICE, CONVERSATION, DialogueState(step="zone", governorate_id=10))
        remaining = raw.ttl(key)
        configured = 1800
        assert configured - 5 <= remaining <= configured
    finally:
        raw.delete(key)
        raw.close()


def test_unreachable_redis_gives_a_fresh_state(monkeypatch):
    dead = RedisDialogueStore("redis://127.0.0.1:1/0", timeout_s=0.2)
    monkeypatch.setattr(memory, "store", lambda: dead)
    state, conversation_id = memory.begin(DEVICE, CONVERSATION)
    assert state == DialogueState() and conversation_id != CONVERSATION
    memory.save(DEVICE, CONVERSATION, DialogueState(step="zone"))
    memory.forget(DEVICE, CONVERSATION)
