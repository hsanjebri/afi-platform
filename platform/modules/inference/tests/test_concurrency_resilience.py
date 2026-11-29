"""`run_chain` with a slot taker: order of events, release, requeue rule, caps. Pure: a fake clock, fake slots."""
import threading

import pytest

from modules.inference.adapters.base import ProviderError
from modules.inference.resilience import ClassPolicy, run_chain

POLICY = ClassPolicy(connect_s=3, read_s=20, attempt_s=25, call_s=60, max_attempts=2, backoff_s=1.0,
                     priority="background")


class Slot:
    def __init__(self, hold_max_s=None):
        self.abort = threading.Event()
        self.hold_max_s = hold_max_s
        self.released = 0

    def release(self):
        self.released += 1


class Env:
    def __init__(self, hold_max_s=None):
        self.t = 100.0
        self.slots: list[Slot] = []
        self.events: list[str] = []
        self.wait_s = 0.0
        self.busy_for: set[str] = set()
        self.hold_max_s = hold_max_s

    def clock(self):
        return self.t

    def acquire(self, model, priority, deadline):
        self.events.append(f"acquire:{model}:{priority}")
        self.t += self.wait_s
        if model in self.busy_for:
            raise ProviderError("busy")
        slot = Slot(self.hold_max_s)
        self.slots.append(slot)
        return slot

    def run(self, models, call, policy=POLICY, **kw):
        return run_chain(models, call, policy, started_at=100.0, model_id=lambda m: m, provider=lambda m: "p",
                         clock=self.clock, sleep=lambda s: None, acquire=self.acquire, **kw)


def test_slot_taken_before_budget_and_released_after():
    env = Env()
    env.wait_s = 7.0
    seen = []

    def call(model, budget):
        seen.append(budget)
        env.events.append("call")
        return "ok"

    out = env.run(["a"], call)
    assert out.value == "ok" and env.events == ["acquire:a:background", "call"]
    assert seen[0].deadline == 107.0 + 25 and seen[0].abort is env.slots[0].abort  # budget starts after the wait
    assert env.slots[0].released == 1
    assert out.attempts[0].latency_ms == 0  # the wait is not the provider's latency


def test_busy_goes_to_next_model_and_is_recorded():
    env = Env()
    env.busy_for = {"a"}
    out = env.run(["a", "b"], lambda m, b: m)
    assert out.value == "b" and [(a.model_id, a.error_kind) for a in out.attempts] == [("a", "busy"), ("b", None)]


def test_wait_that_uses_up_the_call_stops_the_chain_and_releases():
    env = Env()
    env.wait_s = 60.0  # the slot comes exactly at the deadline: 0 s left
    out = env.run(["a", "b"], lambda m, b: pytest.fail("no time left"))
    assert out.value is None and env.slots[0].released == 1 and len(env.slots) == 1


def test_wait_one_second_short_of_the_deadline_still_calls():
    env = Env()
    env.wait_s = 59.0
    seen = []
    out = env.run(["a"], lambda m, b: seen.append(b) or "ok")
    assert out.value == "ok" and seen[0].deadline == 159.0 + 1.0  # attempt window = the 1 s left


def test_hold_max_caps_the_attempt_window():
    env = Env(hold_max_s=4.0)
    seen = []
    env.run(["a"], lambda m, b: seen.append(b) or "ok")
    assert seen[0].deadline == 104.0


def test_preempted_with_abort_set_requeues_without_using_an_attempt():
    env = Env()
    calls = []
    one_attempt = ClassPolicy(3, 20, 25, 60, 1, 1.0, "background")

    def call(model, budget):
        calls.append(budget)
        if len(calls) <= 3:
            budget.abort.set()
            raise ProviderError("preempted")
        return "ok"

    out = env.run(["a"], call, policy=one_attempt)
    assert out.value == "ok" and len(env.slots) == 4 and all(s.released == 1 for s in env.slots)
    assert [(a.attempt, a.error_kind) for a in out.attempts] == [(1, "preempted")] * 3 + [(1, None)]


def test_preempted_without_abort_set_is_not_requeued():
    env = Env()

    def call(model, budget):
        raise ProviderError("preempted")  # nobody asked: a plain non-retryable failure

    out = env.run(["a", "b"], call)
    assert out.value is None and [a.model_id for a in out.attempts] == ["a", "b"]


def test_requeue_loop_ends_at_the_call_deadline():
    env = Env()
    env.wait_s = 20.0

    def call(model, budget):
        budget.abort.set()
        raise ProviderError("preempted")

    out = env.run(["a"], call)
    assert out.value is None and len(env.slots) == 3 and all(s.released == 1 for s in env.slots)


def test_release_on_base_exception():
    env = Env()

    class Stop(BaseException):
        pass

    def call(model, budget):
        raise Stop

    with pytest.raises(Stop):
        env.run(["a"], call)
    assert env.slots[0].released == 1


def test_adopt_hands_the_slot_over():
    env = Env()
    out = env.run(["a"], lambda m, b: "v", adopt=lambda v, slot: (v, slot))
    assert out.value == ("v", env.slots[0]) and env.slots[0].released == 0  # the value's owner releases


def test_no_acquire_is_the_old_behaviour():
    out = run_chain(["a"], lambda m, b: b, POLICY, started_at=100.0, model_id=lambda m: m, provider=lambda m: "p",
                    clock=lambda: 100.0)
    assert out.value.abort is None and out.value.deadline == 125.0
