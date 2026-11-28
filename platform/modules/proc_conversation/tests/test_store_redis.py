"""proc_conversation over a live Redis. Keys live under a unique test prefix and are deleted one by one."""
import time
import uuid

import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available
from modules.proc_conversation import service
from modules.proc_conversation.contract import ConversationState
from modules.proc_conversation.store import RedisConversationStore

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(not redis_available(), reason="Redis unreachable"),
]

OWNER = "user-1"


@pytest.fixture
def prefix():
    return f"afi_test:conversation:{uuid.uuid4().hex}:"


def _raw():
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True)


def _use(monkeypatch, prefix) -> RedisConversationStore:
    store = RedisConversationStore(get_settings().redis_url, prefix=prefix, timeout_s=0.5)
    monkeypatch.setattr(service, "store", lambda: store)
    return store


def test_round_trip_through_redis(monkeypatch, prefix):
    _use(monkeypatch, prefix)
    raw = _raw()
    cid = None
    try:
        turn = service.begin("legal", OWNER, None)
        cid = turn.conversation_id
        state = ConversationState(tender=12, lot=1, sections=("tender",), language="fr")
        service.save("legal", OWNER, cid, state)
        assert raw.get(f"{prefix}legal:{OWNER}:{cid}") == state.model_dump_json()
        again = service.begin("legal", OWNER, cid)
        assert again.continued is True and again.state == state
        assert service.begin("briefing", OWNER, cid).continued is False
        assert service.begin("legal", "user-2", cid).continued is False
    finally:
        if cid:
            raw.delete(f"{prefix}legal:{OWNER}:{cid}")
        raw.close()


def test_save_sets_ttl_and_refreshes_it(monkeypatch, prefix):
    _use(monkeypatch, prefix)
    raw = _raw()
    cid = "D" * 22
    full = f"{prefix}briefing:{OWNER}:{cid}"
    try:
        service.save("briefing", OWNER, cid, ConversationState(tender=5))
        ttl = service.get_conversation_settings().ttl_minutes * 60
        assert ttl - 5 <= raw.ttl(full) <= ttl
        raw.expire(full, 10)
        assert raw.ttl(full) <= 10
        service.save("briefing", OWNER, cid, ConversationState(tender=5))
        assert raw.ttl(full) >= ttl - 5
    finally:
        raw.delete(full)
        raw.close()


def test_forget_deletes_the_key(monkeypatch, prefix):
    _use(monkeypatch, prefix)
    raw = _raw()
    cid = "E" * 22
    full = f"{prefix}legal:{OWNER}:{cid}"
    try:
        service.save("legal", OWNER, cid, ConversationState(tender=5))
        assert raw.exists(full) == 1
        service.forget("legal", OWNER, cid)
        assert raw.exists(full) == 0
    finally:
        raw.delete(full)
        raw.close()


def test_unreachable_redis_answers_within_bound(monkeypatch, prefix):
    dead = RedisConversationStore("redis://127.0.0.1:1/0", prefix=prefix, timeout_s=0.2)
    monkeypatch.setattr(service, "store", lambda: dead)
    started = time.monotonic()
    turn = service.begin("legal", OWNER, "F" * 22)
    service.save("legal", OWNER, turn.conversation_id, ConversationState(tender=5))
    assert time.monotonic() - started < 1.0
    assert turn.continued is False and turn.state == ConversationState()


def test_blackholed_redis_answers_within_bound(monkeypatch, prefix):
    """A non-routable address swallows the connection: the configured timeout still bounds the answer."""
    hole = RedisConversationStore("redis://10.255.255.1:6379/0", prefix=prefix, timeout_s=0.3)
    monkeypatch.setattr(service, "store", lambda: hole)
    started = time.monotonic()
    turn = service.begin("legal", OWNER, "G" * 22)
    assert time.monotonic() - started < 3.0
    assert turn.continued is False and turn.state == ConversationState()
