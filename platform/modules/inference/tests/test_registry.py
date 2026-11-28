import pytest

from modules.inference.contract import UnknownTask
from modules.inference.registry import REGISTRY_FILE, RegistryError, load_registry
from modules.inference.tests.helpers import fake_model, http_model, write_registry

TASK = {"task": "proc.legal_qa", "operation": "generate", "priority": "live", "model": "m1"}


def _load(tmp_path, models, tasks, allow_fake=True, **kw):
    return load_registry(write_registry(tmp_path, models, tasks, **kw), allow_fake=allow_fake)


def test_shipped_registry_loads_and_every_model_is_to_confirm():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    assert [m.id for m in reg.list_models()] == [
        "azure.stt", "azure.tts", "cohere.transcribe_ar", "lunaroute.chat", "lunaroute.embed", "ollama.bge-m3",
        "ollama.chat", "tapra.tts"]
    assert {"proc.legal_qa", "proc.summarise", "dalila.route", "proc.embed", "retrieval.embed",
            "voice.transcribe", "voice.speak"} <= {
        t.task for t in reg.list_tasks()}
    assert all(reg.chain(t.task) for t in reg.list_tasks())
    for t in reg.list_tasks():
        assert all(m.to_confirm for m in reg.chain(t.task))
    assert [m.id for m in reg.chain("dalila.route")] == ["lunaroute.chat", "ollama.chat"]
    assert {m.id: m.clearance for m in map(reg._models.get, ["lunaroute.chat", "ollama.chat"])} == {
        "lunaroute.chat": "internal", "ollama.chat": "confidential"}
    assert [m.id for m in reg.chain("retrieval.embed")] == ["ollama.bge-m3"]
    bge = reg._models["ollama.bge-m3"]
    assert (bge.dimensions, bge.clearance, bge.name) == (1024, "confidential", "bge-m3")


def test_shipped_registry_has_no_fake_model():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    assert all(m.provider != "fake" for m in reg.list_models())


def test_refuses_unknown_fallback(tmp_path):
    with pytest.raises(RegistryError, match="unknown model 'ghost'"):
        _load(tmp_path, [fake_model("m1")], [{**TASK, "fallbacks": ["ghost"]}])


def test_refuses_duplicate_task(tmp_path):
    with pytest.raises(RegistryError, match="duplicate task 'proc.legal_qa'"):
        _load(tmp_path, [fake_model("m1")], [TASK, TASK])


def test_refuses_duplicate_model(tmp_path):
    with pytest.raises(RegistryError, match="duplicate model id 'm1'"):
        _load(tmp_path, [fake_model("m1"), fake_model("m1")], [TASK])


def test_refuses_operation_not_supported_by_chain_model(tmp_path):
    models = [fake_model("m1"), fake_model("m2", operations=("embed",))]
    with pytest.raises(RegistryError, match="model 'm2' does not support 'generate'"):
        _load(tmp_path, models, [{**TASK, "fallbacks": ["m2"]}])


def test_refuses_embed_chain_with_mixed_dimensions(tmp_path):
    models = [fake_model("m1", dimensions=8), fake_model("m2", dimensions=16)]
    task = {**TASK, "operation": "embed", "fallbacks": ["m2"]}
    with pytest.raises(RegistryError, match="disagree on dimensions"):
        _load(tmp_path, models, [task])


def test_refuses_embed_chain_without_dimensions(tmp_path):
    task = {**TASK, "operation": "embed"}
    with pytest.raises(RegistryError, match="no dimensions"):
        _load(tmp_path, [fake_model("m1", dimensions=None)], [task])


def test_refuses_decide_model_without_mode(tmp_path):
    with pytest.raises(RegistryError, match="model 'm1' has no decide_mode"):
        _load(tmp_path, [fake_model("m1", decide_mode=None)], [{**TASK, "operation": "decide"}])


def test_refuses_fake_unless_allowed(tmp_path):
    with pytest.raises(RegistryError, match="allow_fake"):
        _load(tmp_path, [fake_model("m1")], [TASK], allow_fake=False)
    assert _load(tmp_path, [fake_model("m1")], [TASK], allow_fake=True).chain("proc.legal_qa")


def test_refuses_enabled_model_without_adapter(tmp_path):
    models = [http_model("m1", provider="ollama")]
    path = write_registry(tmp_path, models, [TASK])
    with pytest.raises(RegistryError, match="has no adapter"):
        load_registry(path, allow_fake=False, adapter_providers=frozenset({"lunaroute"}))
    disabled = write_registry(tmp_path, [{**models[0], "enabled": False}], [TASK])
    assert load_registry(disabled, allow_fake=False, adapter_providers=frozenset({"lunaroute"}))


def test_refuses_lunaroute_declared_confidential(tmp_path):
    with pytest.raises(RegistryError, match="cannot be cleared above 'internal'"):
        _load(tmp_path, [http_model("m1", clearance="confidential")], [TASK], allow_fake=False)


def test_refuses_unknown_field(tmp_path):
    with pytest.raises(RegistryError, match="api_key"):
        _load(tmp_path, [http_model("m1", api_key="fake-key-do-not-use")], [TASK], allow_fake=False)
    with pytest.raises(RegistryError, match="base_url"):
        _load(tmp_path, [http_model("m1")], [{**TASK, "base_url": "http://x"}], allow_fake=False)


def test_error_never_echoes_the_offending_value(tmp_path):
    with pytest.raises(RegistryError) as err:
        _load(tmp_path, [http_model("m1", price_in_per_mtok="sk-fake-secret-value")], [TASK], allow_fake=False)
    assert "sk-fake-secret-value" not in str(err.value)
    path = tmp_path / "bad.yaml"
    path.write_text("version: 1\nmodels: [sk-fake-secret-value: : :\n", encoding="utf-8")
    with pytest.raises(RegistryError, match="not valid YAML") as err:
        load_registry(path, allow_fake=False)
    assert "sk-fake-secret-value" not in str(err.value)


def test_refuses_wrong_version(tmp_path):
    with pytest.raises(RegistryError, match="version"):
        _load(tmp_path, [fake_model("m1")], [TASK], version=2)


def test_refuses_missing_file_and_non_mapping(tmp_path):
    with pytest.raises(RegistryError, match="cannot be read"):
        load_registry(tmp_path / "nope.yaml", allow_fake=False)
    path = tmp_path / "list.yaml"
    path.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(RegistryError, match="top level"):
        load_registry(path, allow_fake=False)


def test_fingerprint_changes_when_model_changes(tmp_path):
    base = _load(tmp_path, [fake_model("m1", name="a")], [TASK])
    same = _load(tmp_path, [fake_model("m1", name="a")], [TASK])
    other = _load(tmp_path, [fake_model("m1", name="b")], [TASK])
    assert base.fingerprint("proc.legal_qa") == same.fingerprint("proc.legal_qa")
    assert base.fingerprint("proc.legal_qa") != other.fingerprint("proc.legal_qa")


def test_unknown_task_raises_unknown_task(tmp_path):
    reg = _load(tmp_path, [fake_model("m1")], [TASK])
    with pytest.raises(UnknownTask):
        reg.task("proc.nothing")
    with pytest.raises(UnknownTask):
        reg.chain("proc.nothing")


def test_pseudonymise_flag_loads_and_defaults_off(tmp_path):
    reg = _load(tmp_path, [fake_model("m1")], [TASK, {**TASK, "task": "proc.other", "pseudonymise": True}])
    assert reg.task("proc.legal_qa").pseudonymise is False
    assert reg.task("proc.other").pseudonymise is True
    assert reg.fingerprint("proc.legal_qa") != reg.fingerprint("proc.other")


def test_unknown_task_key_still_rejected(tmp_path):
    with pytest.raises(RegistryError, match="pseudonymize"):
        _load(tmp_path, [fake_model("m1")], [{**TASK, "pseudonymize": True}])
    with pytest.raises(RegistryError, match="pseudonymise"):
        _load(tmp_path, [fake_model("m1")], [{**TASK, "pseudonymise": "sometimes"}])


@pytest.mark.parametrize("model_id, accepted", [
    ("m-1234", True), ("m-12345", False), ("m-1234-5678", True), ("m-123456", False),
    ("a" * 128, True), ("a" * 129, False), ("-m", False), ("m id", False), ("m_é", False),
])
def test_model_id_with_five_digit_run_is_rejected(tmp_path, model_id, accepted):
    models = [http_model(model_id)]
    if accepted:
        assert _load(tmp_path, models, [{**TASK, "model": model_id}], allow_fake=False).chain("proc.legal_qa")
    else:
        with pytest.raises(RegistryError, match="egress"):
            _load(tmp_path, models, [{**TASK, "model": model_id}], allow_fake=False)
    # a fake model never leaves, so its id is exempt
    assert _load(tmp_path, [fake_model("m-12345")], [{**TASK, "model": "m-12345"}]).chain("proc.legal_qa")


def test_task_name_that_cannot_be_recorded_is_rejected(tmp_path):
    ok = {**TASK, "task": "a" * 32 + ".b"}
    assert _load(tmp_path, [fake_model("m1")], [{**ok, "task": "a" * 32 + "." + "b" * 64}]).chain("a" * 32 + "." + "b" * 64)
    for name in ("a" * 33 + ".b", "a." + "b" * 65):
        with pytest.raises(RegistryError, match="egress"):
            _load(tmp_path, [fake_model("m1")], [{**TASK, "task": name}])


def test_shipped_registry_passes_egress_shapes():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    assert reg.list_models() and reg.list_tasks()
    assert all(not t.pseudonymise for t in reg.list_tasks())


def test_shipped_speech_models_are_external_internal_and_to_confirm():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    transcribe, speak = reg.task("voice.transcribe"), reg.task("voice.speak")
    assert (transcribe.operation, transcribe.priority, transcribe.model, transcribe.fallbacks) == (
        "transcribe", "live", "cohere.transcribe_ar", ["azure.stt"])
    assert (speak.operation, speak.priority, speak.model, speak.fallbacks) == (
        "speak", "live", "azure.tts", ["tapra.tts"])
    expected = {"cohere.transcribe_ar": ("cohere", "transcribe"), "azure.stt": ("azure", "transcribe"),
                "azure.tts": ("azure", "speak"), "tapra.tts": ("tapra", "speak")}
    for entry in [*reg.chain("voice.transcribe"), *reg.chain("voice.speak")]:
        provider, op = expected[entry.id]
        assert entry.provider == provider and entry.clearance == "internal"
        assert entry.spec.operations == [op] and entry.spec.enabled and entry.to_confirm is True
    assert [m.name for m in reg.chain("voice.transcribe")] == ["cohere-transcribe-arabic-07-2026", "short-audio-v1"]
    assert [m.name for m in reg.chain("voice.speak")] == ["neural-tts-v1", "tapra-speak-v1"]


def test_shipped_lunaroute_chat_is_verbalized_with_reasoning_off():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    luna = reg._models["lunaroute.chat"]
    assert (luna.name, luna.decide_mode, luna.to_confirm) == ("glm-5.3-flash", "verbalized", True)
    assert luna.request_options == {"reasoning_effort": "none"}
    assert reg._models["ollama.chat"].request_options == {}


def test_request_options_are_loaded_and_change_the_fingerprint(tmp_path):
    task = {**TASK, "model": "m1"}
    plain = _load(tmp_path, [http_model("m1")], [task])
    with_opts = _load(tmp_path, [http_model("m1", request_options={"reasoning_effort": "none"})], [task])
    assert plain.chain("proc.legal_qa")[0].request_options == {}
    assert with_opts.chain("proc.legal_qa")[0].request_options == {"reasoning_effort": "none"}
    assert plain.fingerprint("proc.legal_qa") != with_opts.fingerprint("proc.legal_qa")


@pytest.mark.parametrize("options", [
    {"top_p": 0.5},                       # key outside the allow-list
    {"model": "other"},                   # a reserved field is not allow-listed either
    {"reasoning_effort": {"a": 1}},       # non-scalar value
    {"reasoning_effort": ["none"]},
    {"reasoning_effort": None},
])
def test_refuses_bad_request_options(tmp_path, options):
    with pytest.raises(RegistryError, match="model 'm1'"):
        _load(tmp_path, [http_model("m1", request_options=options)], [TASK])


# -- the Tapra derja fallback (#197) -------------------------------------------------------------


def test_shipped_registry_loads_with_tapra_tts():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    tapra = reg._models["tapra.tts"]
    assert (tapra.provider, tapra.name, tapra.clearance) == ("tapra", "tapra-speak-v1", "internal")
    assert tapra.spec.operations == ["speak"] and tapra.spec.enabled is True and tapra.to_confirm is True


def test_voice_speak_falls_back_to_tapra():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    assert [m.id for m in reg.chain("voice.speak")] == ["azure.tts", "tapra.tts"]


def _tapra(clearance: str) -> dict:
    return {"id": "tapra.tts", "provider": "tapra", "name": "tapra-speak-v1", "clearance": clearance,
            "operations": ["speak"], "enabled": True}


SPEAK_TASK = {"task": "voice.speak", "operation": "speak", "priority": "live", "model": "tapra.tts"}


def test_tapra_model_cleared_confidential_is_rejected(tmp_path):
    with pytest.raises(RegistryError, match="cannot be cleared above 'internal'"):
        _load(tmp_path, [_tapra("confidential")], [SPEAK_TASK], allow_fake=False)


def test_tapra_model_cleared_internal_is_accepted(tmp_path):
    reg = _load(tmp_path, [_tapra("internal")], [SPEAK_TASK], allow_fake=False)
    assert reg.chain("voice.speak")[0].clearance == "internal"
