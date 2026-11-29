"""The backend limiter: limit, saturation, live before background, preemption, deadlines, release.

Every wait is an Event or a join with a generous timeout: no test relies on a sleep race.
"""
import threading
import time

import pytest

from modules.inference.backend_limiter import PASSTHROUGH, BackendLimiter, LimiterBusy, Limiters

T = 5.0  # join / wait ceiling for a thing that must happen


def far() -> float:
    return time.monotonic() + 30


class Waiter(threading.Thread):
    """acquire() in a thread; records the slot or the error and when it was admitted."""

    def __init__(self, limiter, priority, deadline=None):
        super().__init__(daemon=True)
        self.limiter, self.priority = limiter, priority
        self.deadline = deadline if deadline is not None else far()
        self.slot = None
        self.error = None
        self.admitted = threading.Event()

    def run(self):
        try:
            self.slot = self.limiter.acquire(self.priority, self.deadline)
            self.admitted.set()
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
            self.admitted.set()


def start(limiter, priority, deadline=None) -> Waiter:
    w = Waiter(limiter, priority, deadline)
    w.start()
    return w


def wait_until(predicate) -> None:
    end = time.monotonic() + T
    while not predicate():
        assert time.monotonic() < end, "condition not reached"
        time.sleep(0.001)


def queued(limiter, live=0, background=0) -> None:
    wait_until(lambda: (s := limiter.snapshot()).waiting_live == live and s.waiting_background == background)


def test_limit_1_serializes():
    lim = BackendLimiter(1)
    first = lim.acquire("live", far())
    second = start(lim, "live")
    queued(lim, live=1)
    assert not second.admitted.is_set()
    first.release()
    assert second.admitted.wait(T) and second.error is None
    assert lim.snapshot().running == 1
    second.slot.release()
    assert lim.snapshot() == lim.snapshot().__class__(running=0, waiting_live=0, waiting_background=0)


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_limit_n_boundaries(limit):
    lim = BackendLimiter(limit)
    held = [lim.acquire("live", far()) for _ in range(limit)]  # n callers: all admitted at once
    assert lim.snapshot().running == limit
    extra = start(lim, "live")  # n+1: waits
    queued(lim, live=1)
    assert not extra.admitted.is_set()
    held[-1].release()  # n-1 running again -> the waiter takes the free slot
    assert extra.admitted.wait(T)
    assert lim.snapshot().running == limit


def test_saturation_live_waiter_precedes_background_waiter():
    lim = BackendLimiter(1)
    running = lim.acquire("live", far())
    bg = start(lim, "background")
    queued(lim, background=1)
    live = start(lim, "live")  # arrives later, is served first
    queued(lim, live=1, background=1)
    running.release()
    assert live.admitted.wait(T) and live.error is None
    assert not bg.admitted.is_set()
    live.slot.release()
    assert bg.admitted.wait(T) and bg.error is None


def test_background_admitted_only_when_no_live_waiting():
    lim = BackendLimiter(2)
    a, b = lim.acquire("live", far()), lim.acquire("live", far())
    live = start(lim, "live")
    bg = start(lim, "background")
    queued(lim, live=1, background=1)
    a.release()  # one slot freed, two waiters: the live one gets it
    assert live.admitted.wait(T)
    assert not bg.admitted.is_set()
    b.release()
    assert bg.admitted.wait(T)


def test_live_fifo_among_live():
    lim = BackendLimiter(1)
    running = lim.acquire("live", far())
    first = start(lim, "live")
    queued(lim, live=1)
    second = start(lim, "live")
    queued(lim, live=2)
    running.release()
    assert first.admitted.wait(T)
    assert not second.admitted.is_set()
    first.slot.release()
    assert second.admitted.wait(T)


def test_background_in_flight_is_preempted_for_live():
    lim = BackendLimiter(1)
    abort = threading.Event()
    bg = lim.acquire("background", far(), abort)  # a background call already in flight, limit 1
    live = start(lim, "live")
    wait_until(abort.is_set)  # the live arrival took the slot back
    assert not live.admitted.is_set()  # ... but the slot is only free once the background call lets go
    t0 = time.monotonic()
    bg.release()
    assert live.admitted.wait(T) and live.error is None
    assert time.monotonic() - t0 < 1.0  # served at the release, not at the background time limit
    assert bg.preempted is True


def test_preempt_newest_background_only():
    lim = BackendLimiter(3)
    events = [threading.Event() for _ in range(3)]
    slots = [lim.acquire("background", far(), e) for e in events]  # oldest first
    live = start(lim, "live")
    wait_until(events[2].is_set)
    assert [e.is_set() for e in events] == [False, False, True]  # the newest, and only one for one live call
    slots[2].release()
    assert live.admitted.wait(T)
    assert [e.is_set() for e in events[:2]] == [False, False]
    for s in slots:
        s.release()
    live.slot.release()


def test_two_live_waiters_preempt_two_background_calls():
    lim = BackendLimiter(2)
    events = [threading.Event(), threading.Event()]
    slots = [lim.acquire("background", far(), e) for e in events]
    l1, l2 = start(lim, "live"), start(lim, "live")
    wait_until(lambda: all(e.is_set() for e in events))
    for s in slots:
        s.release()
    assert l1.admitted.wait(T) and l2.admitted.wait(T)


def test_live_slot_is_never_preempted():
    lim = BackendLimiter(1)
    running = lim.acquire("live", far())
    waiter = start(lim, "live")
    queued(lim, live=1)
    assert running.preempted is False
    running.release()
    assert waiter.admitted.wait(T)


def test_background_without_abort_support_bounded_by_hold_max():
    """The limiter hands the caller the bound (`hold_max_s`) for a background slot only; the caller caps
    that attempt's deadline with it, so a backend that ignores `abort` still frees the slot in time
    (the wiring test proves the cap end to end). A live slot carries no bound."""
    limiters = Limiters(1)
    bg = limiters.acquire("ollama", "background", far(), hold_max_s=0.2)
    assert bg.hold_max_s == 0.2 and bg.abort is not None
    bg.release()
    live = limiters.acquire("ollama", "live", far(), hold_max_s=0.2)
    assert live.hold_max_s is None
    live.release()


def test_wait_timeout_raises_busy_at_exact_deadline():
    lim = BackendLimiter(1)
    held = lim.acquire("live", far())
    deadline = time.monotonic() + 0.1
    start_t = time.monotonic()
    with pytest.raises(LimiterBusy):
        lim.acquire("live", deadline)
    waited = time.monotonic() - start_t
    assert 0.09 <= waited < 1.0
    assert lim.snapshot().waiting_live == 0  # the timed-out waiter is gone
    # one tick before the deadline a release is still honoured
    w = start(lim, "live", time.monotonic() + T)
    queued(lim, live=1)
    held.release()
    assert w.admitted.wait(T) and w.error is None


def test_deadline_already_past_busy_without_waiting():
    lim = BackendLimiter(1)
    lim.acquire("live", far())
    t0 = time.monotonic()
    for priority in ("live", "background"):
        with pytest.raises(LimiterBusy):
            lim.acquire(priority, time.monotonic() - 1)
        with pytest.raises(LimiterBusy):
            lim.acquire(priority, time.monotonic())
    assert time.monotonic() - t0 < 0.5
    assert lim.snapshot().waiting_live == 0 and lim.snapshot().waiting_background == 0


def test_free_slot_is_granted_whatever_the_deadline():
    lim = BackendLimiter(1)
    slot = lim.acquire("live", time.monotonic() - 1)
    assert lim.snapshot().running == 1
    slot.release()


def test_timed_out_live_waiter_lets_background_in():
    lim = BackendLimiter(1)
    held = lim.acquire("background", far())
    bg = start(lim, "background")
    queued(lim, background=1)
    with pytest.raises(LimiterBusy):
        lim.acquire("live", time.monotonic() + 0.05)
    held.release()
    assert bg.admitted.wait(T)


def test_release_on_exception_and_baseexception():
    lim = BackendLimiter(1)
    with pytest.raises(RuntimeError):
        with lim.acquire("live", far()):
            raise RuntimeError("boom")
    assert lim.snapshot().running == 0

    class Stop(BaseException):
        pass

    with pytest.raises(Stop):
        with lim.acquire("live", far()):
            raise Stop
    assert lim.snapshot().running == 0
    lim.acquire("live", time.monotonic() - 1).release()  # the slot is really free again


def test_double_release_noop():
    lim = BackendLimiter(1)
    slot = lim.acquire("live", far())
    other = start(lim, "live")
    queued(lim, live=1)
    slot.release()
    assert other.admitted.wait(T)
    slot.release()  # a second release must not free the slot the other call now holds
    assert lim.snapshot().running == 1
    with pytest.raises(LimiterBusy):
        lim.acquire("live", time.monotonic() + 0.02)


def test_limit_0_passthrough():
    limiters = Limiters(0)
    slots = [limiters.acquire("ollama", "background", far()) for _ in range(50)]
    assert all(s is PASSTHROUGH for s in slots)
    assert limiters.snapshot() == {}
    assert PASSTHROUGH.abort is None
    PASSTHROUGH.release()
    with PASSTHROUGH:
        pass
    with pytest.raises(ValueError):
        BackendLimiter(0)


def test_overrides_and_independent_backends():
    limiters = Limiters(1, {"lunaroute": 2})
    a = limiters.acquire("ollama", "live", far())
    b = limiters.acquire("lunaroute", "live", far())  # another backend: its own counter
    c = limiters.acquire("lunaroute", "live", far())
    assert limiters.snapshot()["ollama"].running == 1 and limiters.snapshot()["lunaroute"].running == 2
    with pytest.raises(LimiterBusy):
        limiters.acquire("ollama", "live", time.monotonic() + 0.02)
    for s in (a, b, c):
        s.release()


def test_no_thread_started():
    before = set(threading.enumerate())
    lim = BackendLimiter(2)
    slots = [lim.acquire("live", far()) for _ in range(2)]
    with pytest.raises(LimiterBusy):
        lim.acquire("background", time.monotonic())
    for s in slots:
        s.release()
    Limiters(1).acquire("x", "live", far()).release()
    assert set(threading.enumerate()) <= before
