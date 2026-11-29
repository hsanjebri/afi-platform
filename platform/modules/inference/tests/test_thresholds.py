"""Decision thresholds: schema, loading, fingerprints, applicability and the single boundary (#24)."""
import pytest

from modules.inference import contract
from modules.inference.contract import CallUsage, Decision, DecisionThreshold
from modules.inference.registry import RegistryError, load_registry
from modules.inference.runtime import use_runtime
from modules.inference.tests import threshold_helpers
from modules.inference.tests.helpers import fake_model, write_registry
from modules.inference.tests.test_service import harness  # noqa: F401  (fixture)
from modules.inference.tests.threshold_helpers import probe_request, threshold_runtime

TASK = {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "m1"}


def block(**over) -> dict:
    return threshold_helpers.block(**{"model": "m1", **over})


def _load(tmp_path, thresholds, models=None, tasks=None):
    path = write_registry(tmp_path, models or [fake_model("m1")], tasks or [TASK], thresholds=thresholds)
    return load_registry(path, allow_fake=True)


def test_value_zero_refused(tmp_path):
    with pytest.raises(RegistryError, match="value"):
        _load(tmp_path, {"proc.pick": block(value=0.0)})


def test_value_one_accepted(tmp_path):
    assert _load(tmp_path, {"proc.pick": block(value=1.0)}).threshold("proc.pick").value == 1.0


def test_value_above_one_refused(tmp_path):
    with pytest.raises(RegistryError, match="value"):
        _load(tmp_path, {"proc.pick": block(value=1.0001)})


def test_accepted_9_refused(tmp_path):
    with pytest.raises(RegistryError, match="accepted"):
        _load(tmp_path, {"proc.pick": block(accepted=9)})


def test_accepted_10_loaded(tmp_path):
    assert _load(tmp_path, {"proc.pick": block(accepted=10)}).threshold("proc.pick").accepted == 10


def test_measured_requires_report(tmp_path):
    with pytest.raises(RegistryError, match="report"):
        _load(tmp_path, {"proc.pick": block(report="")})
    with pytest.raises(RegistryError, match="simulated report"):
        _load(tmp_path, {"proc.pick": block(report="simulated:not-run")})
    assert DecisionThreshold(**block(basis="simulated", report="simulated:not-run")).basis == "simulated"


def test_registry_fingerprint_unchanged_by_threshold(tmp_path):
    bare = _load(tmp_path, None)
    with_t = _load(tmp_path, {"proc.pick": block()})
    assert with_t.threshold("proc.pick") is not None and bare.threshold("proc.pick") is None
    assert bare.fingerprint("proc.pick") == with_t.fingerprint("proc.pick")


def _decision(p_choice: float, model="fake.a") -> Decision:
    usage = CallUsage(provider="fake", model=model, latency_ms=1, trace_id="t")
    return Decision(task="proc.pick", choice="alpha-option", usage=usage,
                    probabilities={"alpha-option": p_choice, "beta-option": 1 - p_choice})


def _threshold(value=0.7) -> DecisionThreshold:
    return DecisionThreshold(**block(value=value))


def test_meets_exactly_at_value():
    assert contract.meets(_decision(0.7), _threshold(0.7)) is True


def test_meets_rejects_value_minus_1e4():
    assert contract.meets(_decision(0.7 - 1e-4), _threshold(0.7)) is False
    assert contract.meets(_decision(0.7 + 1e-4), _threshold(0.7)) is True


def test_measured_matching_threshold_is_applicable(harness):  # noqa: F811
    rt = threshold_runtime(harness)
    with use_runtime(rt):
        assert contract.applicable_threshold(probe_request()).value == 0.7
        assert contract.threshold("proc.pick").basis == "measured"


def test_simulated_never_applicable(harness):  # noqa: F811
    rt = threshold_runtime(harness, basis="simulated", report="simulated:not-run")
    with use_runtime(rt):
        assert contract.threshold("proc.pick") is not None
        assert contract.applicable_threshold(probe_request()) is None


def test_stale_model_fingerprint_not_applicable(harness):  # noqa: F811
    rt = threshold_runtime(harness, model_fingerprint=threshold_helpers.HEX_A)
    with use_runtime(rt):
        assert contract.applicable_threshold(probe_request()) is None


def test_stale_request_fingerprint_not_applicable(harness):  # noqa: F811
    rt = threshold_runtime(harness)
    with use_runtime(rt):
        assert contract.applicable_threshold(probe_request()) is not None
        assert contract.applicable_threshold(probe_request(options=["alpha-option", "beta-option"])) is None
        changed = probe_request(messages=[{"role": "user", "content": "other probe", "level": "public"}])
        assert contract.applicable_threshold(changed) is None


def test_model_option_change_makes_the_block_stale(harness):  # noqa: F811
    stale = threshold_runtime(harness)
    other = harness.build(subdir="third", models=[
        fake_model("fake.a", decide_mode="verbalized"), fake_model("fake.b", decide_mode="verbalized"),
        fake_model("fake.low", clearance="internal")], thresholds={"proc.pick": stale.registry.threshold(
            "proc.pick").model_dump()})
    with use_runtime(other):
        assert contract.applicable_threshold(probe_request()) is None


def test_request_fingerprint_ignores_deadline():
    a, b = probe_request(), probe_request(deadline_s=5.0)
    assert contract.request_fingerprint(a) == contract.request_fingerprint(b)
    assert contract.request_fingerprint(a) != contract.request_fingerprint(probe_request(options_level="internal"))


def test_decision_from_another_model_is_not_covered(harness):  # noqa: F811
    rt = threshold_runtime(harness)
    with use_runtime(rt):
        assert contract.applicable_threshold(probe_request(), _decision(0.9, model="fake.a")) is not None
        assert contract.applicable_threshold(probe_request(), _decision(0.9, model="fake.b")) is None


def test_unknown_task_is_not_applicable(harness):  # noqa: F811
    with use_runtime(harness.build()):
        assert contract.applicable_threshold(probe_request(task="proc.ghost")) is None


def test_model_fingerprint_is_stable_and_follows_the_model(harness):  # noqa: F811
    with use_runtime(harness.build()):
        a, b = contract.model_fingerprint("fake.a"), contract.model_fingerprint("fake.b")
        assert a == contract.model_fingerprint("fake.a") and a != b
        with pytest.raises(contract.NoModelAvailable):
            contract.model_fingerprint("ghost")
    flipped = harness.build(subdir="flip", models=[
        fake_model("fake.a", decide_mode="verbalized"), fake_model("fake.b", decide_mode="verbalized"),
        fake_model("fake.low", clearance="internal")])
    with use_runtime(flipped):
        assert contract.model_fingerprint("fake.a") != a  # decide_mode is part of what the model answers
