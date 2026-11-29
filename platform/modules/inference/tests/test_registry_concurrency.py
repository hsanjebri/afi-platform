"""The per-model concurrency cap and its live reserve in the registry (#23). Fake values only."""
import pytest
from pydantic import ValidationError

from modules.inference.contract import ModelSpec
from modules.inference.registry import REGISTRY_FILE, RegistryError, load_registry
from modules.inference.tests.helpers import fake_model, write_registry

TASK = {"task": "proc.t", "operation": "generate", "priority": "live", "model": "m1"}


def _load(tmp_path, **extra):
    return load_registry(write_registry(tmp_path, [fake_model("m1", **extra)], [TASK]), allow_fake=True)


def test_default_is_no_cap_and_a_reserve_of_one(tmp_path):
    entry = _load(tmp_path).chain("proc.t")[0]
    assert entry.max_concurrent is None
    assert entry.live_reserve == 1


def test_cap_of_one_is_accepted_and_reaches_the_entry(tmp_path):
    entry = _load(tmp_path, max_concurrent=1, live_reserve=0).chain("proc.t")[0]
    assert (entry.max_concurrent, entry.live_reserve) == (1, 0)


def test_cap_of_zero_is_refused(tmp_path):
    with pytest.raises(RegistryError):
        _load(tmp_path, max_concurrent=0)


def test_reserve_equal_to_the_cap_is_accepted(tmp_path):
    assert _load(tmp_path, max_concurrent=3, live_reserve=3).chain("proc.t")[0].live_reserve == 3


def test_reserve_above_the_cap_is_refused(tmp_path):
    with pytest.raises(RegistryError, match="live_reserve"):
        _load(tmp_path, max_concurrent=3, live_reserve=4)


def test_negative_reserve_is_refused(tmp_path):
    with pytest.raises(RegistryError):
        _load(tmp_path, max_concurrent=3, live_reserve=-1)


def test_the_spec_enforces_the_same_rule():
    base = dict(id="m", provider="fake", name="m", clearance="internal", operations=["generate"])
    assert ModelSpec(**base, max_concurrent=2, live_reserve=2).max_concurrent == 2
    with pytest.raises(ValidationError):
        ModelSpec(**base, max_concurrent=2, live_reserve=3)


def test_the_cap_is_part_of_the_cache_fingerprint(tmp_path):
    plain = _load(tmp_path).fingerprint("proc.t")
    capped = _load(tmp_path, max_concurrent=2).fingerprint("proc.t")
    assert plain != capped


def test_shipped_registry_caps_the_real_models_and_leaves_room_for_live():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    caps = {m.id: m for m in reg.list_models() if m.max_concurrent is not None}
    assert {"lunaroute.chat", "ollama.chat"} <= set(caps)
    assert all(m.max_concurrent - m.live_reserve >= 1 for m in caps.values())
