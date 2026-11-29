"""Assistant memory over a live Redis, under a unique test prefix. Keys are deleted one by one, never a flush."""
import secrets

import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available
from modules.dalila_assistant import memory
from modules.dalila_assistant.routes.base import AssistantState
from modules.dalila_assistant.store import PREFIX, RedisAssistantStore

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(not redis_available(), reason="Redis unreachable"),
]

DEVICE = "device-redis-0123456"
CONVERSATION = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def prefixed(monkeypatch):
    """A store under `afi:dalila_assistant:v1:test-<random>:`, and a raw client to read and clean its keys."""
    prefix = f"{PREFIX}test-{secrets.token_hex(6)}:"
    store = RedisAssistantStore(get_settings().redis_url, timeout_s=0.5, prefix=prefix)
    monkeypatch.setattr(memory, "store", lambda: store)
    raw = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        yield prefix, raw
    finally:
        for found in raw.scan_iter(match=prefix + "*"):
            raw.delete(found)
        raw.close()


def test_production_prefix():
    assert PREFIX == "afi:dalila_assistant:v1:"


def test_round_trip_through_redis(prefixed):
    prefix, raw = prefixed
    key = f"{prefix}{DEVICE}:{CONVERSATION}"
    state = AssistantState(guided_conversation_id="f" * 32, guided_step="ranked", listed_lot_ids=(1, 2, 3),
                           focus_zone_code=4, focus_lot_ids=(2,), cursor=1, last_route="next_lot",
                           language="ar", script="arabic")
    memory.save(DEVICE, CONVERSATION, state)
    assert raw.get(key) == state.model_dump_json()
    assert memory.begin(DEVICE, CONVERSATION) == (state, CONVERSATION)
    other_state, other_id = memory.begin("device-redis-other1", CONVERSATION)
    assert other_state == AssistantState() and other_id != CONVERSATION
    memory.forget(DEVICE, CONVERSATION)
    assert raw.exists(key) == 0


def test_the_ttl_is_the_configured_idle_time(prefixed):
    prefix, raw = prefixed
    memory.save(DEVICE, CONVERSATION, AssistantState(focus_zone_code=4))
    remaining = raw.ttl(f"{prefix}{DEVICE}:{CONVERSATION}")
    assert 1800 - 5 <= remaining <= 1800


def test_unreachable_redis_gives_a_fresh_state(monkeypatch):
    dead = RedisAssistantStore("redis://127.0.0.1:1/0", timeout_s=0.2)
    monkeypatch.setattr(memory, "store", lambda: dead)
    state, conversation_id = memory.begin(DEVICE, CONVERSATION)
    assert state == AssistantState() and conversation_id != CONVERSATION
    memory.save(DEVICE, CONVERSATION, AssistantState(focus_zone_code=4))
    memory.forget(DEVICE, CONVERSATION)
