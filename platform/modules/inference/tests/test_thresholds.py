"""Decision thresholds: schema, loading, fingerprints, applicability and the single boundary (#24)."""
import hashlib

import pytest

from modules.inference.contract import DecisionThreshold
from modules.inference.registry import RegistryError, load_registry
from modules.inference.tests.helpers import fake_model, write_registry

HEX_A = hashlib.sha256(b"a").hexdigest()
HEX_B = hashlib.sha256(b"b").hexdigest()
TASK = {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "m1"}


def block(**over) -> dict:
    return {"value": 0.7, "model": "m1", "model_fingerprint": HEX_A, "request_fingerprint": HEX_B,
            "basis": "measured", "report": "report-001", "accepted": 12, **over}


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
