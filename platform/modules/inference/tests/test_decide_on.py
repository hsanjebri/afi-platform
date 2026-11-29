"""decide_on: a decision served by one named model, through the same protection gate (#24)."""
import pytest

from modules.inference.cache import BoundedCache, MemoryCache
from modules.inference.contract import NoModelAvailable, PolicyBlocked, decide, decide_on
from modules.inference.runtime import use_runtime
from modules.inference.tests.helpers import fake_model, http_model
from modules.inference.tests.test_service import CONFIDENTIAL, harness, pick  # noqa: F401  (fixture)

EXTERNAL_TASKS = [{"task": "proc.pick", "operation": "decide", "priority": "live", "model": "fake.a",
                   "fallbacks": ["lunaroute.ext"]}]


def _external_models():
    return [fake_model("fake.a", decide_mode="logprobs"), http_model("lunaroute.ext")]


def test_decide_on_uses_named_model(harness):  # noqa: F811
    rt = harness.build()
    with use_runtime(rt):
        d = decide_on(pick(), "fake.b")
    assert d.usage.model == "fake.b" and d.method == "verbalized"
    assert [c[1] for c in rt.test_adapter.calls] == ["fake.b"]  # the primary is not tried first


def test_decide_on_does_not_fall_back(harness):  # noqa: F811
    rt = harness.build(script={"fake.b": ["fail:server_error"] * 3})
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        decide_on(pick(), "fake.b")
    assert {c[1] for c in rt.test_adapter.calls} == {"fake.b"}


@pytest.mark.parametrize("model", ["ghost", "fake.low"])  # not a model at all / a model outside the chain
def test_decide_on_unknown_model_refused(harness, model):  # noqa: F811
    rt = harness.build()
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        decide_on(pick(), model)
    assert rt.test_adapter.calls == []


def test_decide_on_refuses_confidential_to_external_model(harness):  # noqa: F811
    rt = harness.build(models=_external_models(), tasks=EXTERNAL_TASKS)
    request = pick(messages=CONFIDENTIAL, options_level="confidential")
    with use_runtime(rt):
        with pytest.raises(PolicyBlocked):
            decide_on(request, "lunaroute.ext")
        assert decide_on(request, "fake.a").usage.model == "fake.a"  # the local model still serves it
    assert [c[1] for c in rt.test_adapter.calls] == ["fake.a"]


def test_decide_on_not_cached_as_decide(harness):  # noqa: F811
    rt = harness.build(cache=BoundedCache(MemoryCache(), breaker_s=10))
    with use_runtime(rt):
        first = decide(pick())
        assert first.usage.model == "fake.a" and decide(pick()).usage.cached is True  # decide shares its cache
        on_b = decide_on(pick(), "fake.b")  # not served from decide's cached answer
        again = decide_on(pick(), "fake.b")  # nor written for the next call
    assert on_b.usage.model == "fake.b" and on_b.usage.cached is False and again.usage.cached is False
    assert [c[1] for c in rt.test_adapter.calls] == ["fake.a", "fake.b", "fake.b"]
