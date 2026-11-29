import pytest

from kernel.config import InferenceSettings, Settings
from kernel.data_levels import DATA_LEVELS, clearance_allows
from modules.inference.contract import (
    DecideRequest, EmbedRequest, GenerateRequest, Message, NoModelAvailable, OperationMismatch,
    PolicyBlocked, TranscribeRequest, UnknownTask,
)
from modules.inference.gate import gate
from modules.inference.registry import REGISTRY_FILE
from modules.inference.runtime import build_runtime, shutdown
from modules.inference.tests.helpers import fake_model, http_model, write_registry
from modules.inference.tests.netaudit import NetworkAudit


def make_rt(tmp_path, models, tasks, *, ollama_url=None, local_hosts="", allow_fake=True, anthropic_url=None):
    path = write_registry(tmp_path, models, tasks)
    inf = InferenceSettings(_env_file=None, registry_file=path, allow_fake=allow_fake, cache_enabled=False,
                            meter="off", ollama_base_url=ollama_url, local_hosts=local_hosts,
                            anthropic_base_url=anthropic_url)
    rt = build_runtime(Settings(_env_file=None, inference=inf))
    return rt


def gen(level, task="proc.t"):
    return GenerateRequest(task=task, messages=[Message(role="user", content="x", level=level)])


def task(name="proc.t", model="m1", fallbacks=(), operation="generate"):
    return {"task": name, "operation": operation, "priority": "live", "model": model, "fallbacks": list(fallbacks)}


def test_check_order_unknown_then_mismatch_then_policy(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", clearance="public")], [task()])
    with pytest.raises(UnknownTask):
        gate(rt, gen("public", task="proc.nope"), "generate")
    with pytest.raises(OperationMismatch):  # a task registered for generate, called as embed, with a level that
        gate(rt, EmbedRequest(task="proc.t", texts=["x"], level="personal"), "embed")  # would also be blocked
    with pytest.raises(PolicyBlocked):
        gate(rt, gen("confidential"), "generate")
    shutdown(rt)


@pytest.mark.parametrize("clearance", ["public", "internal", "confidential"])
@pytest.mark.parametrize("level", [*DATA_LEVELS, None])
def test_policy_boundaries(tmp_path, clearance, level):
    rt = make_rt(tmp_path, [fake_model("m1", clearance=clearance)], [task()])
    request = gen(level)
    if clearance_allows(clearance, level):
        assert [m.id for m in gate(rt, request, "generate").eligible] == ["m1"]
    else:
        with pytest.raises(PolicyBlocked) as info:
            gate(rt, request, "generate")
        assert info.value.level == ("confidential" if level is None else level)
    shutdown(rt)


def test_personal_is_refused_by_every_clearance(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", clearance="confidential")], [task()])
    with pytest.raises(PolicyBlocked):
        gate(rt, gen("personal"), "generate")
    shutdown(rt)


def test_unlabelled_options_make_a_decision_confidential(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", clearance="internal")], [task(operation="decide")])
    request = DecideRequest(task="proc.t", messages=[Message(role="user", content="x", level="public")],
                            options=["a", "b"])
    with pytest.raises(PolicyBlocked) as info:
        gate(rt, request, "decide")
    assert info.value.level == "confidential"
    shutdown(rt)


def test_non_local_ollama_is_capped_at_internal(tmp_path):
    models = [{**http_model("o", provider="ollama", clearance="confidential")}]
    tasks = [task(model="o")]
    (tmp_path / "a").mkdir()
    remote = make_rt(tmp_path / "a", models, tasks, ollama_url="https://models.example.org")
    with pytest.raises(PolicyBlocked) as info:
        gate(remote, gen("confidential"), "generate")
    assert info.value.clearance == "internal"
    assert [m.id for m in gate(remote, gen("internal"), "generate").eligible] == ["o"]
    (tmp_path / "b").mkdir()
    local = make_rt(tmp_path / "b", models, tasks, ollama_url="http://127.0.0.1:1")
    assert [m.id for m in gate(local, gen("confidential"), "generate").eligible] == ["o"]
    (tmp_path / "c").mkdir()
    listed = make_rt(tmp_path / "c", models, tasks, ollama_url="https://models.internal.test",
                     local_hosts="models.internal.test")
    assert [m.id for m in gate(listed, gen("confidential"), "generate").eligible] == ["o"]
    for rt in (remote, local, listed):
        shutdown(rt)


@pytest.mark.parametrize("anthropic_url", [None, "https://anthropic.example.test", "http://127.0.0.1:1"])
@pytest.mark.parametrize("level,allowed", [("public", True), ("internal", True), ("confidential", False),
                                           ("personal", False), (None, False)])
def test_anthropic_task_is_capped_at_internal(tmp_path, anthropic_url, level, allowed):
    # an external provider: a remote URL, a loopback URL (never "local" for a non-local provider) or none
    models = [http_model("a1", provider="anthropic", decide_mode="verbalized")]
    rt = make_rt(tmp_path, models, [task(model="a1")], anthropic_url=anthropic_url)
    if allowed:
        assert [m.id for m in gate(rt, gen(level), "generate").eligible] == ["a1"]
    else:
        with pytest.raises(PolicyBlocked) as info:
            gate(rt, gen(level), "generate")
        assert info.value.clearance == "internal"
    shutdown(rt)


def test_anthropic_and_openai_cannot_be_declared_above_internal(tmp_path):
    from modules.inference.registry import RegistryError
    for provider in ("anthropic", "openai"):
        models = [http_model("a1", provider=provider, clearance="confidential", decide_mode="verbalized")]
        (tmp_path / provider).mkdir()
        with pytest.raises(RegistryError):
            make_rt(tmp_path / provider, models, [task(model="a1")])


def test_uncleared_primary_is_skipped_for_cleared_fallback(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", clearance="internal"), fake_model("m2", clearance="confidential")],
                 [task(fallbacks=["m2"])])
    assert [m.id for m in gate(rt, gen("confidential"), "generate").eligible] == ["m2"]
    assert [m.id for m in gate(rt, gen("internal"), "generate").eligible] == ["m1", "m2"]
    shutdown(rt)


def test_disabled_primary_is_skipped(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", enabled=False), fake_model("m2")], [task(fallbacks=["m2"])])
    assert [m.id for m in gate(rt, gen("public"), "generate").eligible] == ["m2"]
    shutdown(rt)


def test_no_enabled_model_is_no_model_available(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", enabled=False)], [task()])
    with pytest.raises(NoModelAvailable):
        gate(rt, gen("confidential"), "generate")  # not PolicyBlocked: nothing is configured to serve it
    shutdown(rt)


def test_model_without_the_operation_is_filtered(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", operations=("generate",))], [task()])
    assert gate(rt, gen("public"), "generate").eligible[0].id == "m1"
    with pytest.raises(NoModelAvailable):
        gate(rt, gen("public"), "stream")  # a generate task may be streamed only by a model that streams
    shutdown(rt)


def test_stream_accepts_a_generate_task(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1")], [task()])
    assert gate(rt, gen("public"), "stream").task == "proc.t"
    shutdown(rt)


def test_require_local_follows_the_level(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1")], [task()])
    flags = {lv: gate(rt, gen(lv), "generate").require_local for lv in ("public", "internal", "confidential")}
    assert flags == {"public": False, "internal": False, "confidential": True}
    assert gate(rt, gen(None), "generate").require_local is True
    shutdown(rt)


def test_gate_does_no_io(tmp_path):
    models = [http_model("l", provider="lunaroute"), {**http_model("o", provider="ollama", clearance="confidential")}]
    rt = make_rt(tmp_path, models, [task(model="l", fallbacks=["o"])], ollama_url="https://models.example.org")
    with NetworkAudit() as audit:
        assert gate(rt, gen("internal"), "generate").eligible
        with pytest.raises(PolicyBlocked):
            gate(rt, gen("confidential"), "generate")
        with pytest.raises(UnknownTask):
            gate(rt, gen("public", task="proc.nope"), "generate")
    audit.assert_no_network()
    shutdown(rt)


def test_stream_on_pseudonymising_task_is_refused(tmp_path):
    rt = make_rt(tmp_path, [fake_model("m1", clearance="public")], [{**task(), "pseudonymise": True}])
    with NetworkAudit() as audit:
        with pytest.raises(OperationMismatch, match="pseudonymises its text and cannot stream") as info:
            gate(rt, gen("personal"), "stream")  # refused before the level is looked at
        assert "'proc.t'" in str(info.value)
        assert gate(rt, gen("public"), "generate").task == "proc.t"
    audit.assert_no_network()
    (tmp_path / "p").mkdir()
    plain = make_rt(tmp_path / "p", [fake_model("m1")], [task()])
    assert gate(plain, gen("public"), "stream").task == "proc.t"
    shutdown(rt)
    shutdown(plain)


# ---- hands-free voice (#91): the local-only transcription task ----

def _transcribe(task_name, level="confidential"):
    return TranscribeRequest(task=task_name, audio=b"\x00\x00", mime_type="audio/wav", level=level)


def _shipped_rt(**settings):
    inf = InferenceSettings(_env_file=None, registry_file=REGISTRY_FILE, allow_fake=False, cache_enabled=False,
                            meter="off", **settings)
    return build_runtime(Settings(_env_file=None, inference=inf))


def test_transcribe_local_refuses_non_local_destination(tmp_path):
    """An enabled external engine is never eligible for a local-only task, at any level: the audio stays here."""
    model = {"id": "ext", "provider": "cohere", "name": "ext", "clearance": "internal", "operations": ["transcribe"]}
    local_task = {**task("voice.transcribe_local", "ext", operation="transcribe"), "local_only": True}
    for level in ("public", "internal", "confidential"):
        rt = make_rt(tmp_path, [model], [local_task])
        with pytest.raises(NoModelAvailable) as info:
            gate(rt, _transcribe("voice.transcribe_local", level), "transcribe")
        assert "local-only" in str(info.value)
        shutdown(rt)


def test_transcribe_local_raises_no_model_available_when_none_enabled():
    """The shipped registry has no local engine, even with every configurable provider on a loopback address."""
    rt = _shipped_rt(ollama_base_url="http://127.0.0.1:11434", openai_base_url="http://127.0.0.1:8000/v1")
    with pytest.raises(NoModelAvailable):
        gate(rt, _transcribe("voice.transcribe_local"), "transcribe")
    shutdown(rt)


def test_voice_transcribe_unchanged():
    """Dalila and push-to-talk (#61) still use the external engines at their own level."""
    rt = _shipped_rt()
    result = gate(rt, _transcribe("voice.transcribe", "internal"), "transcribe")
    assert [m.id for m in result.eligible] == ["cohere.transcribe_ar", "azure.stt"]
    assert result.require_local is False
    with pytest.raises(PolicyBlocked):
        gate(rt, _transcribe("voice.transcribe", "confidential"), "transcribe")
    shutdown(rt)
