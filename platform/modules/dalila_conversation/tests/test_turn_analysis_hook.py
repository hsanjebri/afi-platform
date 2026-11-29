"""The analysis hook of `converse`: background, bounded, codes only, and never able to change or delay a reply."""
import json
import socket
import threading
import time

import pytest

from kernel.events import bus
from modules.dalila_conversation import analysis_runner, memory, service, turn_analysis
from modules.dalila_conversation.analysis_runner import AnalysisRunner
from modules.dalila_conversation.contract import (
    ANALYSIS_UNKNOWN, TURN_ANALYSED, ConverseRequest, DialogueState, TurnAnalysis,
)
from modules.dalila_conversation.tests.analysis_helpers import FakeDecide, fake_ref
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.identity import contract as identity

SENTINEL = "SENTINEL-TEXT-7731"
EMAIL = "ali.ben@example.tn"
SESSION_KEYS = {"session_ref", "session_key_fp", "actor_kind"}
CODE_KEYS = {"profile", "intent", "stage", "sentiment"}
GOOD = TurnAnalysis(profile="company", intent="browse_lots", stage="comparing", sentiment="neutral")


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(identity, "visitor_session_ref", fake_ref)
    memory.reset()
    analysis_runner.reset()
    yield
    analysis_runner.reset()
    memory.reset()


@pytest.fixture
def analysed():
    got: list = []
    bus.subscribe(TURN_ANALYSED, got.append)
    yield got
    bus.unsubscribe(TURN_ANALYSED, got.append)


@pytest.fixture
def world_used(monkeypatch):
    stub_agent(monkeypatch)
    with using(world()):
        yield


def turn(**fields):
    return service.converse(ConverseRequest(device_id=DEVICE, **fields))


def install(analyse, queue_max: int = 32) -> AnalysisRunner:
    runner = AnalysisRunner(analyse=analyse, queue_max=queue_max)
    analysis_runner.reset(runner)
    return runner


@pytest.fixture
def network_calls(monkeypatch):
    """Every name resolution and connection of any thread during the test (cross-module test helpers are not importable)."""
    calls: list = []

    def record(kind):
        def watcher(*args, **kwargs):
            calls.append((kind, args[:2]))
            raise OSError("network closed in this test")
        return watcher
    monkeypatch.setattr(socket, "getaddrinfo", record("resolve"))
    monkeypatch.setattr(socket.socket, "connect", lambda self, address: record("connect")(self, address))
    return calls


def stable(reply):
    return reply.model_dump(exclude={"conversation_id"})


def test_reply_identical_with_analysis_failing(world_used, analysed, monkeypatch):
    baseline = turn(text="bonjour je cherche un terrain")
    tried = []

    def down(text):
        tried.append(text)
        raise RuntimeError("model down")
    boom = install(down)
    failing = turn(text="bonjour je cherche un terrain")
    assert boom.wait_idle() and analysed == []
    assert tried == ["bonjour je cherche un terrain"]       # the analysis really ran, and failed
    assert stable(failing) == stable(baseline)

    def broken_runner():
        raise RuntimeError("runner down")
    monkeypatch.setattr(analysis_runner, "runner", broken_runner)   # a runner that cannot be built changes nothing
    assert stable(turn(text="bonjour je cherche un terrain")) == stable(baseline)


def test_reply_on_time_with_saturated_queue(world_used, analysed):
    started, release = threading.Event(), threading.Event()

    def slow(text):
        started.set()
        release.wait(10)
        return GOOD

    baseline = turn(text="bonjour je cherche un terrain")
    runner = install(slow, queue_max=2)
    turn(text="bonjour je cherche un terrain")
    assert started.wait(5)                                  # the worker holds one turn, blocked in the model
    durations, replies = [], []
    for _ in range(8):                                      # two fill the queue, the other six are dropped
        begin = time.monotonic()
        replies.append(turn(text="bonjour je cherche un terrain"))
        durations.append(time.monotonic() - begin)
    assert runner.pending() == 3                            # 1 in the model + 2 queued: the queue stayed bounded
    assert max(durations) < 1.0
    assert all(stable(reply) == stable(baseline) for reply in replies)
    release.set()
    assert runner.wait_idle()
    assert len(analysed) == 3                               # the dropped turns left no event and no error


def test_queue_full_drops_without_blocking():
    started, release = threading.Event(), threading.Event()

    def slow(text):
        started.set()
        release.wait(10)
        return GOOD

    runner = AnalysisRunner(analyse=slow, publish=lambda result, ref: None, queue_max=2)
    ref = fake_ref("c" * 32)
    assert runner.submit("un", ref) is True
    assert started.wait(5)
    begin = time.monotonic()
    accepted = [runner.submit(f"texte {i}", ref) for i in range(6)]
    assert time.monotonic() - begin < 0.5
    assert accepted == [True, True, False, False, False, False]
    release.set()
    assert runner.wait_idle()
    runner.stop()


def test_payload_only_codes_and_ref(world_used, analysed, monkeypatch):
    monkeypatch.setattr(turn_analysis.inference, "decide", FakeDecide(0.9))
    runner = install(turn_analysis.analyse_turn)
    reply = turn(text=SENTINEL)
    assert runner.wait_idle()
    (event,) = analysed
    assert event.name == TURN_ANALYSED and event.source == "dalila_conversation"
    assert set(event.payload) == CODE_KEYS | SESSION_KEYS
    assert event.payload["session_ref"] == fake_ref(reply.conversation_id).ref
    dumped = json.dumps(event.payload)
    assert SENTINEL not in dumped and reply.conversation_id not in dumped and DEVICE not in dumped


def test_decide_receives_redacted_text_only(world_used, monkeypatch):
    fake = FakeDecide(0.9)
    monkeypatch.setattr(turn_analysis.inference, "decide", fake)
    runner = install(turn_analysis.analyse_turn)
    turn(text=f"écrivez à {EMAIL} pour un terrain")
    assert runner.wait_idle()
    assert len(fake.requests) == 4
    for request in fake.requests:
        assert all(EMAIL not in message.content for message in request.messages)
    assert fake.requests[0].messages[1].content == "écrivez à [EMAIL] pour un terrain"


def test_no_non_local_call(world_used, analysed, network_calls):
    tried = []

    def real(text):
        tried.append(text)
        return turn_analysis.analyse_turn(text)
    runner = install(real)                                  # the shipped registry, no model configured in tests
    turn(text="bonjour je cherche un terrain")
    assert runner.wait_idle()
    assert network_calls == []
    assert tried == ["bonjour je cherche un terrain"]       # the analysis really ran, over no network
    assert analysed == []                                   # no model reachable: a failure stores nothing


def test_button_turn_not_submitted(world_used, analysed, monkeypatch):
    fake = FakeDecide(0.9)
    monkeypatch.setattr(turn_analysis.inference, "decide", fake)
    runner = install(turn_analysis.analyse_turn)
    turn(text="bonjour je cherche un terrain")              # control: a typed turn is analysed
    assert runner.wait_idle() and len(fake.requests) == 4 and len(analysed) == 1
    fake.requests.clear()
    analysed.clear()
    turn(choice="governorate:10")
    memory.save(DEVICE, "d" * 32, DialogueState(step="area", governorate_id=10, zone_code=1))
    service.converse(ConverseRequest(device_id=DEVICE, conversation_id="d" * 32, text="5000"))   # a bare number
    service.converse(ConverseRequest(device_id=DEVICE, conversation_id="d" * 32, text="ok"))     # 2 letters
    assert runner.wait_idle() and runner.pending() == 0
    assert fake.requests == [] and analysed == []


def test_without_a_session_key_nothing_is_queued(world_used, monkeypatch):
    seen = []
    runner = install(lambda text: seen.append(text))
    monkeypatch.setattr(identity, "visitor_session_ref",
                        lambda cid: (_ for _ in ()).throw(identity.SessionRefKeyMissing("no key")))
    turn(text="bonjour je cherche un terrain")
    assert runner.wait_idle() and seen == [] and ANALYSIS_UNKNOWN == "unknown"
