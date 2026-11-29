"""Backend concurrency through the whole call path: a slow single-slot backend serves live before background.

The blocking adapter double holds a call until the test opens its gate and watches `budget.abort` like the
real HTTP client. Waits are Events and bounded polls; no assertion depends on a sleep winning a race.
"""
import gc
import time

import pytest

from modules.inference.contract import (
    DecideRequest,
    EmbedRequest,
    GenerateRequest,
    NoModelAvailable,
    SpeakRequest,
    StreamInterrupted,
    TranscribeRequest,
    decide,
    embed,
    generate,
    health,
    speak,
    stream,
    transcribe,
)
from modules.inference.runtime import describe, shutdown, use_runtime
from modules.inference.tests.concurrency_helpers import (
    HOLD,
    T,
    GateAdapter,
    make_runtime,
    rows,
    spawn,
    wait_until,
)


@pytest.fixture
def make(tmp_path):
    built = []

    def _make(*args, **kw):
        rt = make_runtime(tmp_path, *args, **kw)
        built.append(rt)
        return rt

    yield _make
    for rt in built:
        shutdown(rt, timeout_s=0.5)


def msg(text: str):
    return [{"role": "user", "content": text, "level": "public"}]


def gen(task: str, text: str):
    return generate(GenerateRequest(task=task, messages=msg(text)))


def running(rt, provider="fake") -> int:
    return rt.limiters.snapshot()[provider].running


def far() -> float:
    return time.monotonic() + 60


# -- the proof of the issue ---------------------------------------------------------------------


def test_live_never_queued_behind_background_single_slot(make):
    """Single-slot slow backend, a background call in flight: the live call is answered without waiting
    for the background call to finish; the background call finishes afterwards, once."""
    rt = make(limit=1)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        bg = spawn(lambda: gen("proc.bg", HOLD + "bg"))
        assert ad.started[HOLD + "bg"].wait(T)
        t0 = time.monotonic()
        live = gen("proc.live", "live-1")  # background still holding: its gate is closed
        live_s = time.monotonic() - t0
        assert not ad.gates[HOLD + "bg"].is_set() and not bg.finished.is_set()
        assert live.text.startswith("fake-")
        assert live_s < 2.0  # served at the preemption, not at the background time limit (600 s)
        # the background call is queued again and restarts on the single slot once the live call is done
        wait_until(lambda: ad.count("start", HOLD + "bg") == 2, "background restarted")
        ad.gates[HOLD + "bg"].set()
        assert bg.finished.wait(T) and bg.error is None
    assert ad.count("abort", HOLD + "bg") == 1
    assert ad.count("done", HOLD + "bg") == 1  # one background request completed
    assert ad.max_running == 1  # the limit held the whole time
    assert running(rt) == 0
    wait_until(lambda: len(rt.test_sink.rows) >= 3)
    assert [r.attempt for r in rows(rt, task="proc.bg", outcome="ok")] == [1]


def test_background_requeued_not_counted_as_attempt(make):
    """One attempt allowed: the preemption must not use it up."""
    rt = make(limit=1, background_max_attempts=1)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        bg = spawn(lambda: gen("proc.bg", HOLD + "bg"))
        assert ad.started[HOLD + "bg"].wait(T)
        gen("proc.live", "live-1")
        wait_until(lambda: ad.count("start", HOLD + "bg") == 2)
        ad.gates[HOLD + "bg"].set()
        assert bg.finished.wait(T) and bg.error is None
    wait_until(lambda: len(rows(rt, task="proc.bg")) == 2)
    kinds = sorted((r.outcome, r.error_kind, r.attempt) for r in rows(rt, task="proc.bg"))
    assert kinds == [("failed", "preempted", 1), ("ok", None, 1)]


def test_two_background_calls_one_slot_run_one_at_a_time(make):
    rt = make(limit=1)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        first = spawn(lambda: gen("proc.bg", HOLD + "one"))
        assert ad.started[HOLD + "one"].wait(T)
        second = spawn(lambda: gen("proc.bg", HOLD + "two"))
        wait_until(lambda: rt.limiters.snapshot()["fake"].waiting_background == 1)
        assert not ad.started[HOLD + "two"].is_set()  # a background call never preempts another
        ad.gates[HOLD + "one"].set()
        assert ad.started[HOLD + "two"].wait(T)
        ad.gates[HOLD + "two"].set()
        assert first.finished.wait(T) and second.finished.wait(T)
    assert ad.max_running == 1 and ad.count("abort", HOLD + "one") == 0


# -- saturation, busy, deadlines ----------------------------------------------------------------


def test_saturation_live_busy_falls_to_next_model(make):
    rt = make(limit=1, queue_wait_max_s=0.05)
    held = rt.limiters.acquire("fake", "live", far())  # the fake backend is full and stays full
    with use_runtime(rt):
        t0 = time.monotonic()
        result = gen("proc.live_fb", "hello")
        assert time.monotonic() - t0 < 2.0
    held.release()
    assert result.usage.model == "ollama.b" and result.usage.fallback_used is True
    wait_until(lambda: len(rt.test_sink.rows) >= 2)
    # main's meter convention (#23): a refusal by either limiter is a `busy` row (nothing sent, no tokens,
    # no cost), not a failure
    assert [(r.model, r.error_kind, r.attempt, r.cost_usd) for r in rows(rt, outcome="busy")] == [
        ("fake.a", "busy", 0, 0.0)]
    assert rows(rt, outcome="failed") == []
    assert rt.test_adapter.calls == []  # busy: the full backend was never called


def test_live_busy_without_fallback_is_no_model_available(make):
    rt = make(limit=1, queue_wait_max_s=0.05)
    held = rt.limiters.acquire("fake", "live", far())
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable, match="busy"):
            gen("proc.live", "hello")
    held.release()
    assert rt.limiters.snapshot()["fake"].waiting_live == 0


def test_background_wait_ends_busy_at_call_s(make):
    """Live work never lets go: the background call ends `busy` at its own call limit, not later."""
    rt = make(limit=1, background_call_s=0.2)
    held = rt.limiters.acquire("fake", "live", far())
    with use_runtime(rt):
        call = spawn(lambda: gen("proc.bg", "later"))
        assert call.finished.wait(T)
    held.release()
    assert isinstance(call.error, NoModelAvailable) and "busy" in str(call.error)
    assert 0.19 <= call.elapsed < 2.0


def test_wait_counts_against_call_s(make):
    """The budget is computed after the wait: a call that waited has less time left, never a stale deadline."""
    rt = make(limit=1, live_call_s=1.0, live_attempt_s=1.0, live_read_s=1.0)
    ad: GateAdapter = rt.test_adapter
    held = rt.limiters.acquire("fake", "live", far())
    with use_runtime(rt):
        call = spawn(lambda: gen("proc.live", "waited"))
        wait_until(lambda: rt.limiters.snapshot()["fake"].waiting_live == 1)
        time.sleep(0.4)  # the wait itself; only the lower bound below depends on it
        held.release()
        assert call.finished.wait(T) and call.error is None
    (budget,) = ad.budgets["waited"]
    assert budget.remaining() >= 0 and budget.deadline - time.monotonic() < 0.7  # ~1.0 s minus the wait


def test_live_wait_longer_than_call_s_is_busy(make):
    rt = make(limit=1, live_call_s=0.2, queue_wait_max_s=5)
    held = rt.limiters.acquire("fake", "live", far())
    with use_runtime(rt):
        t0 = time.monotonic()
        with pytest.raises(NoModelAvailable):
            gen("proc.live", "x")
        assert 0.19 <= time.monotonic() - t0 < 2.0  # bounded by call_s, not by queue_wait_max_s
    held.release()


def test_background_without_abort_support_is_bounded_by_hold_max(make):
    """An adapter that cannot abort: the background attempt is capped at `background_hold_max_s`, and the
    live call waits at most that long (not the 120 s attempt limit)."""
    rt = make(GateAdapter(honors_abort=False), limit=1, background_hold_max_s=0.3, queue_wait_max_s=5)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        bg = spawn(lambda: gen("proc.bg", HOLD + "bg"))
        assert ad.started[HOLD + "bg"].wait(T)
        (b,) = ad.budgets[HOLD + "bg"]
        assert b.deadline - time.monotonic() <= 0.3
        t0 = time.monotonic()
        live = gen("proc.live", "live-1")
        waited = time.monotonic() - t0
        assert live.text and 0.05 <= waited < 2.0  # admitted when the capped call ended
        assert bg.finished.wait(T)
    assert ad.count("abort", HOLD + "bg") == 0 and ad.count("deadline", HOLD + "bg") == 1
    assert isinstance(bg.error, NoModelAvailable)  # the capped call ended on its deadline


def test_abort_capable_adapter_is_not_capped(make):
    rt = make(limit=1, background_hold_max_s=0.3)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        bg = spawn(lambda: gen("proc.bg", HOLD + "bg"))
        assert ad.started[HOLD + "bg"].wait(T)
        (b,) = ad.budgets[HOLD + "bg"]
        assert b.deadline - time.monotonic() > 5  # the 120 s attempt window, no hold cap
        assert b.abort is not None
        ad.gates[HOLD + "bg"].set()
        assert bg.finished.wait(T)


# -- release ------------------------------------------------------------------------------------


def test_slot_released_on_provider_error(make):
    rt = make(limit=1)
    rt.test_adapter._script["fake.a"] = ["fail:auth"]
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable):
            gen("proc.live", "x")
    assert running(rt) == 0


def test_slot_released_on_base_exception(make):
    class Stop(BaseException):
        pass

    rt = make(limit=1)

    def boom(call, budget):
        raise Stop

    rt.test_adapter.chat = boom
    with use_runtime(rt):
        with pytest.raises(Stop):
            gen("proc.live", "x")
    assert running(rt) == 0


def test_slot_released_between_retries(make):
    """A retryable failure releases the slot before the backoff and takes one again for the retry."""
    rt = make(limit=1)
    rt.test_adapter._script["fake.a"] = ["fail:server", "ok"]
    with use_runtime(rt):
        assert gen("proc.live", "x").text
    assert running(rt) == 0 and len(rt.test_adapter.calls) == 2


# -- streams ------------------------------------------------------------------------------------


def test_stream_holds_slot_until_close(make):
    rt = make(limit=1, queue_wait_max_s=0.05)
    with use_runtime(rt):
        s = stream(GenerateRequest(task="proc.live", messages=msg("streamed")))
        first = next(s)
        assert first.text != "" and running(rt) == 1  # not released at the first chunk
        with pytest.raises(NoModelAvailable, match="busy"):
            gen("proc.live", "other")
        s.close()
        assert running(rt) == 0
        assert gen("proc.live", "other").text


def test_stream_exhausted_releases_slot(make):
    rt = make(limit=1)
    with use_runtime(rt):
        chunks = list(stream(GenerateRequest(task="proc.live", messages=msg("streamed"))))
    assert chunks[-1].done is True and running(rt) == 0


def test_stream_dropped_releases_slot(make):
    rt = make(limit=1)
    with use_runtime(rt):
        s = stream(GenerateRequest(task="proc.live", messages=msg("streamed")))
        next(s)
        assert running(rt) == 1
        del s
        gc.collect()
    assert running(rt) == 0


def test_stream_interrupted_releases_slot(make):
    rt = make(limit=1, live_call_s=0.3)
    with use_runtime(rt):
        s = stream(GenerateRequest(task="proc.live", messages=msg("streamed")))
        next(s)
        time.sleep(0.35)  # the whole-call deadline passes
        with pytest.raises(StreamInterrupted):
            next(s)
        assert running(rt) == 0


def test_stream_live_preempts_background_generate(make):
    rt = make(limit=1)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        bg = spawn(lambda: gen("proc.bg", HOLD + "bg"))
        assert ad.started[HOLD + "bg"].wait(T)
        t0 = time.monotonic()
        s = stream(GenerateRequest(task="proc.live", messages=msg("streamed")))
        assert next(s).text != "" and time.monotonic() - t0 < 2.0
        assert not ad.gates[HOLD + "bg"].is_set()
        s.close()
        wait_until(lambda: ad.count("start", HOLD + "bg") == 2)
        ad.gates[HOLD + "bg"].set()
        assert bg.finished.wait(T) and bg.error is None
    assert ad.max_running == 1


# -- every operation goes through the limit -----------------------------------------------------


OPERATIONS = {
    "generate": ("fake", lambda: gen("proc.live", "x")),
    "decide": ("fake", lambda: decide(DecideRequest(task="proc.pick", messages=msg("x"),
                                                     options=["a", "b"], options_level="public"))),
    "embed": ("fake", lambda: embed(EmbedRequest(task="proc.vec", texts=["x"], level="public"))),
    "transcribe": ("azure", lambda: transcribe(TranscribeRequest(
        task="voice.transcribe", audio=b"x", mime_type="audio/wav", level="internal"))),
    "speak": ("azure", lambda: speak(SpeakRequest(
        task="voice.speak", text="bonjour", language="fr-FR", level="internal"))),
}


@pytest.mark.parametrize("operation", list(OPERATIONS))
def test_every_operation_is_limited(make, operation):
    provider, run = OPERATIONS[operation]
    rt = make(limit=1, queue_wait_max_s=0.05)
    held = rt.limiters.acquire(provider, "live", far())
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable, match="busy"):
            run()
        held.release()
        run()  # the slot is free again: the same call is served
    assert rt.limiters.snapshot()[provider].running == 0


# -- default behaviour, health ------------------------------------------------------------------


def test_limit_0_unchanged_behaviour(make):
    rt = make(limit=0)
    ad: GateAdapter = rt.test_adapter
    with use_runtime(rt):
        bg = spawn(lambda: gen("proc.bg", HOLD + "bg"))
        assert ad.started[HOLD + "bg"].wait(T)
        assert gen("proc.live", "live-1").text  # no limit: served alongside, nothing is taken back
        assert not ad.gates[HOLD + "bg"].is_set() and not bg.finished.is_set()
        assert ad.count("abort", HOLD + "bg") == 0
        ad.gates[HOLD + "bg"].set()
        assert bg.finished.wait(T) and bg.error is None
    assert rt.limiters.snapshot() == {} and describe(rt)["limiters"] == {}
    (b,) = ad.budgets[HOLD + "bg"]
    assert b.abort is None


def test_health_reports_counts(make):
    rt = make(limit=1)
    held = rt.limiters.acquire("fake", "background", far())
    with use_runtime(rt):
        waiter = spawn(lambda: gen("proc.live", "x"))
        wait_until(lambda: rt.limiters.snapshot()["fake"].waiting_live == 1)
        details = health().details
        assert details["limiters"] == {"fake": {"running": 1, "waiting_live": 1, "waiting_background": 0}}
        held.release()
        assert waiter.finished.wait(T) and waiter.error is None
    assert describe(rt)["limiters"]["fake"] == {"running": 0, "waiting_live": 0, "waiting_background": 0}


def test_limiter_state_holds_no_payload(make):
    rt = make(limit=1)
    with use_runtime(rt):
        gen("proc.live", "SECRET-PROMPT-TEXT-42")
        text = repr(describe(rt)["limiters"]) + repr(rt.limiters.snapshot())
    assert "SECRET" not in text
