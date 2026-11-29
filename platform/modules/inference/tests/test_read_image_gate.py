"""The gate refuses every level but public for `read_image`, before it looks at any model.

The runtime is a stub and the model entries are built directly (never through the registry), so these
tests hold whatever the registry accepts or refuses.
"""
import types

import pytest

from kernel.data_levels import DATA_LEVELS
from modules.inference.cache import cacheable
from modules.inference.contract import (
    ModelSpec, NoModelAvailable, OperationMismatch, PolicyBlocked, ReadImageRequest, TaskSpec,
    GenerateRequest, Message, TranscribeRequest,
)
from modules.inference.gate import gate
from modules.inference.registry import ModelEntry

PNG = b"\x89PNG\r\n\x1a\n" + b"body"
BASE_URLS = {"ollama": "http://127.0.0.1:11434", "lunaroute": "https://lunaroute.invalid"}

# (id, provider, clearance): a local model cleared above public, a local one cleared public, loopback Ollama,
# and an external model (an external provider cannot be cleared above internal)
MODELS = {
    "fake_conf": ("fake_conf", "fake", "confidential"),
    "fake_pub": ("fake_pub", "fake", "public"),
    "ollama_conf": ("ollama_conf", "ollama", "confidential"),
    "luna_int": ("luna_int", "lunaroute", "internal"),
    "luna_pub": ("luna_pub", "lunaroute", "public"),
}


def entry(key, *, enabled=True, operations=("read_image",)):
    mid, provider, clearance = MODELS[key]
    return ModelEntry(spec=ModelSpec(id=mid, provider=provider, name="to-confirm-vision", clearance=clearance,
                                     operations=list(operations), enabled=enabled))


class StubRegistry:
    def __init__(self, models, *, operation="read_image", name="ocr.read_page"):
        self._spec = TaskSpec(task=name, operation=operation, priority="background",
                              model=models[0].id, fallbacks=[m.id for m in models[1:]])
        self._models = models

    def task(self, name):
        return self._spec

    def chain(self, name):
        return list(self._models)


def stub_rt(models, **kw):
    return types.SimpleNamespace(registry=StubRegistry(models, **kw), base_urls=BASE_URLS,
                                 settings=types.SimpleNamespace(local_host_names=frozenset()))


def req(level):
    return ReadImageRequest(task="ocr.read_page", image=PNG, mime_type="image/png", languages=("fra",), level=level)


NON_PUBLIC = [None, "internal", "confidential", "personal"]


@pytest.mark.parametrize("level", NON_PUBLIC)
@pytest.mark.parametrize("key", list(MODELS))
def test_gate_refuses_non_public_before_candidates(key, level):
    rt = stub_rt([entry(key)])
    with pytest.raises(PolicyBlocked) as info:
        gate(rt, req(level), "read_image")
    assert info.value.clearance == "public"
    assert info.value.level == ("confidential" if level is None else level)


@pytest.mark.parametrize("level", NON_PUBLIC)
def test_refused_even_when_every_model_is_disabled(level):
    rt = stub_rt([entry("fake_conf", enabled=False), entry("luna_int", enabled=False)])
    with pytest.raises(PolicyBlocked):  # not NoModelAvailable
        gate(rt, req(level), "read_image")


@pytest.mark.parametrize("level", NON_PUBLIC)
def test_refused_even_when_no_model_lists_the_operation(level):
    rt = stub_rt([entry("fake_conf", operations=("generate",))])
    with pytest.raises(PolicyBlocked):
        gate(rt, req(level), "read_image")


def test_every_level_is_covered():
    assert sorted(set(NON_PUBLIC) - {None}) == sorted(set(DATA_LEVELS) - {"public"})


@pytest.mark.parametrize("key", ["fake_pub", "luna_pub", "ollama_conf"])
def test_public_passes_with_an_enabled_model(key):
    result = gate(stub_rt([entry(key)]), req("public"), "read_image")
    assert result.level == "public"
    assert [m.id for m in result.eligible] == [key]


def test_public_with_every_model_disabled_is_no_model():
    rt = stub_rt([entry("fake_pub", enabled=False), entry("luna_pub", enabled=False)])
    with pytest.raises(NoModelAvailable):
        gate(rt, req("public"), "read_image")


def test_operation_mismatch_still_comes_first():
    rt = stub_rt([entry("fake_pub", operations=("generate",))], operation="generate")
    with pytest.raises(OperationMismatch):
        gate(rt, req("personal"), "read_image")


def test_other_operations_are_unchanged():
    rt = stub_rt([entry("luna_int", operations=("generate",))], operation="generate", name="proc.t")
    request = GenerateRequest(task="proc.t", messages=[Message(role="user", content="x", level="internal")])
    assert [m.id for m in gate(rt, request, "generate").eligible] == ["luna_int"]


def test_transcribe_keeps_accepting_internal():
    rt = stub_rt([entry("luna_int", operations=("transcribe",))], operation="transcribe", name="proc.t")
    request = TranscribeRequest(task="proc.t", audio=b"x", mime_type="audio/wav", level="internal")
    assert [m.id for m in gate(rt, request, "transcribe").eligible] == ["luna_int"]


def test_cacheable_read_image_only_when_public():
    assert cacheable("read_image", "public") is True
    assert cacheable("read_image", "internal") is False
    assert cacheable("read_image", "confidential") is False
    assert cacheable("read_image", "personal") is False
    assert cacheable("read_image", None) is False
