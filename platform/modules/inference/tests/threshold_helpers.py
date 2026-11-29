"""Fixtures shared by the threshold tests: a runtime whose registry carries a threshold block."""
import hashlib

from modules.inference.contract import DecideRequest
from modules.inference.thresholds import request_fingerprint

HEX_A = hashlib.sha256(b"a").hexdigest()
HEX_B = hashlib.sha256(b"b").hexdigest()
OPTIONS = ["alpha-option", "beta-option", "gamma-option"]


def probe_request(**over) -> DecideRequest:
    data = {"task": "proc.pick", "messages": [{"role": "user", "content": "probe text", "level": "public"}],
            "options": OPTIONS, "options_level": "public", **over}
    return DecideRequest(**data)


def block(**over) -> dict:
    return {"value": 0.7, "model": "fake.a", "model_fingerprint": HEX_A, "request_fingerprint": HEX_B,
            "basis": "measured", "report": "report-001", "accepted": 12, **over}


def threshold_runtime(harness, request: DecideRequest | None = None, **over):
    """A runtime whose `proc.pick` threshold matches the current model and `request` (unless overridden)."""
    first = harness.build(subdir="first")
    fields = {"model_fingerprint": first.registry.model_fingerprint("fake.a"),
              "request_fingerprint": request_fingerprint(request or probe_request()), **over}
    return harness.build(subdir="second", thresholds={"proc.pick": block(**fields)})
