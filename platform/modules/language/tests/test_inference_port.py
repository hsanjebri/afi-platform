import logging
import threading
import time

import pytest
from pydantic import BaseModel, ValidationError

from modules.inference import contract as inference
from modules.language import inference_port as port

SECRET = "zzq-invented-visitor-sentence-7731"
TASK = "language.detect"


def _usage():
    return inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")


def _decision(choice="fr"):
    return inference.Decision(task=TASK, choice=choice, probabilities={"fr": 0.8, "aeb": 0.2}, usage=_usage())


def _generated(text="bonjour"):
    return inference.GenerateResult(task="language.rewrite_reply", text=text, usage=_usage())


def _decide(task_text="hello", level=None, budget=2.0):
    return port.call_decide(TASK, "Pick one.", task_text, ["aeb", "fr"], level, budget)


def test_success_returns_used(monkeypatch):
    monkeypatch.setattr(inference, "decide", lambda request: _decision())
    monkeypatch.setattr(inference, "generate", lambda request: _generated("salut"))
    decision, status = _decide()
    assert status == "used" and decision.choice == "fr"
    text, status = port.call_generate("language.rewrite_reply", "Rewrite.", "hello", "public", 2.0)
    assert (text, status) == ("salut", "used")


def test_policy_blocked_returns_blocked(monkeypatch):
    def refuse(request):
        raise inference.PolicyBlocked(TASK, "confidential", "internal")

    monkeypatch.setattr(inference, "decide", refuse)
    monkeypatch.setattr(inference, "generate", refuse)
    assert _decide() == (None, "blocked")
    assert port.call_generate(TASK, "i", "t", None, 2.0) == (None, "blocked")


def test_no_model_available_returns_unavailable(monkeypatch):
    def down(request):
        raise inference.NoModelAvailable("none")

    monkeypatch.setattr(inference, "decide", down)
    assert _decide() == (None, "unavailable")


def test_unexpected_exception_returns_unavailable(monkeypatch):
    def boom(request):
        raise RuntimeError("boom")

    def invalid(request):
        class M(BaseModel):
            x: int
        M(x="not a number")

    for fn in (boom, invalid):
        monkeypatch.setattr(inference, "decide", fn)
        assert _decide() == (None, "unavailable")
    with pytest.raises(ValidationError):
        invalid(None)


def test_request_building_failure_is_unavailable(monkeypatch):
    monkeypatch.setattr(inference, "decide", lambda request: _decision())
    assert port.call_decide(TASK, "i", "t", ["only-one"], None, 2.0) == (None, "unavailable")


def test_slow_call_returns_timeout_within_budget(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(inference, "decide", lambda request: release.wait(5) or _decision())
    start = time.monotonic()
    result = _decide(budget=0.2)
    elapsed = time.monotonic() - start
    release.set()
    assert result == (None, "timeout")
    assert elapsed < 1.0


def test_full_pool_returns_busy_without_calling(monkeypatch):
    calls = []
    monkeypatch.setattr(inference, "decide", lambda request: calls.append(1) or _decision())
    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(port, "_SLOTS", full)
    assert _decide() == (None, "busy")
    assert calls == []


def test_slot_released_after_abandoned_call_finishes(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(inference, "decide", lambda request: release.wait(5) or _decision())
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(port, "_SLOTS", slots)
    assert _decide(budget=0.1) == (None, "timeout")
    assert _decide(budget=0.1) == (None, "busy")  # the abandoned call still holds its slot
    release.set()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and not slots.acquire(blocking=False):
        time.sleep(0.01)
    else:
        slots.release()
    monkeypatch.setattr(inference, "decide", lambda request: _decision())
    assert _decide() [1] == "used"


@pytest.mark.parametrize("level", [None, "public", "internal", "confidential", "personal"])
def test_level_passed_unchanged(monkeypatch, level):
    seen = []
    monkeypatch.setattr(inference, "decide", lambda request: seen.append(request) or _decision())
    monkeypatch.setattr(inference, "generate", lambda request: seen.append(request) or _generated())
    _decide(level=level)
    port.call_generate("language.rewrite_reply", "Rewrite.", "hello", level, 2.0)
    assert len(seen) == 2
    for request in seen:
        system, user = request.messages
        assert system.role == "system" and system.level == "public" and system.content in ("Pick one.", "Rewrite.")
        assert user.role == "user" and user.level == level and user.content == "hello"


def test_options_level_public(monkeypatch):
    seen = []
    monkeypatch.setattr(inference, "decide", lambda request: seen.append(request) or _decision())
    _decide(level="personal")
    assert seen[0].options_level == "public" and seen[0].options == ["aeb", "fr"]


def test_no_text_in_logs(monkeypatch, caplog):
    def leak(request):
        raise RuntimeError(request.messages[1].content)

    def refuse(request):
        raise inference.PolicyBlocked(TASK, "confidential", "internal")

    caplog.set_level(logging.DEBUG)
    for fn in (leak, refuse):
        monkeypatch.setattr(inference, "decide", fn)
        assert _decide(SECRET)[0] is None
    release = threading.Event()
    monkeypatch.setattr(inference, "decide", lambda request: release.wait(5) or _decision())
    assert _decide(SECRET, budget=0.1) == (None, "timeout")
    release.set()
    assert caplog.records
    assert SECRET not in caplog.text
    assert all(SECRET not in str(r.args) for r in caplog.records)


def test_call_decide_passes_budget_plus_grace_as_deadline(monkeypatch):
    seen = []
    monkeypatch.setattr(inference, "decide", lambda request: seen.append(request) or _decision())
    _decide(budget=2.0)
    assert seen[0].deadline_s == pytest.approx(2.0 + port.DEADLINE_GRACE_S)


def test_call_generate_passes_budget_plus_grace_as_deadline(monkeypatch):
    seen = []
    monkeypatch.setattr(inference, "generate", lambda request: seen.append(request) or _generated())
    port.call_generate("language.rewrite_reply", "Rewrite.", "hello", "public", 4.0)
    assert seen[0].deadline_s == pytest.approx(4.0 + port.DEADLINE_GRACE_S)


def test_grace_is_positive():
    assert port.DEADLINE_GRACE_S > 0


def _scripted_clock(monkeypatch, started, finished):
    """The caller thread reads `started`; the pool thread (which records the finish time) reads `finished`."""
    main = threading.current_thread()

    def clock():
        return started if threading.current_thread() is main else finished

    monkeypatch.setattr(port, "_now", clock)


def _down(request):
    raise inference.NoModelAvailable("none")


def test_failure_finished_after_budget_is_timeout(monkeypatch):
    monkeypatch.setattr(inference, "decide", _down)
    _scripted_clock(monkeypatch, 100.0, 102.0)
    assert _decide(budget=2.0) == (None, "timeout")


def test_failure_finished_before_budget_stays_unavailable(monkeypatch):
    monkeypatch.setattr(inference, "decide", _down)
    _scripted_clock(monkeypatch, 100.0, 102.0 - 0.001)
    assert _decide(budget=2.0) == (None, "unavailable")


def test_answer_finished_after_budget_is_timeout_not_used(monkeypatch):
    monkeypatch.setattr(inference, "decide", lambda request: _decision())
    _scripted_clock(monkeypatch, 100.0, 102.0)
    assert _decide(budget=2.0) == (None, "timeout")


def test_answer_finished_before_budget_is_used(monkeypatch):
    monkeypatch.setattr(inference, "decide", lambda request: _decision("aeb"))
    _scripted_clock(monkeypatch, 100.0, 102.0 - 0.001)
    decision, status = _decide(budget=2.0)
    assert status == "used" and decision.choice == "aeb"


def test_blocked_finished_before_budget_stays_blocked(monkeypatch):
    def refuse(request):
        raise inference.PolicyBlocked(TASK, "confidential", "internal")

    monkeypatch.setattr(inference, "decide", refuse)
    _scripted_clock(monkeypatch, 100.0, 102.0 - 0.001)
    assert _decide(budget=2.0) == (None, "blocked")


def test_slow_call_then_no_model_available_is_timeout(monkeypatch):
    release = threading.Event()

    def slow_then_down(request):
        release.wait(5)
        raise inference.NoModelAvailable("deadline")

    monkeypatch.setattr(inference, "decide", slow_then_down)
    result = _decide(budget=0.1)
    release.set()
    assert result == (None, "timeout")
