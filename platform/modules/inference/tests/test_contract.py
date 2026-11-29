from typing import get_args

import pytest
from pydantic import ValidationError

from modules.inference import contract
from modules.inference.contract import *  # noqa: F403

USAGE = {"provider": "ollama", "model": "m", "latency_ms": 0, "trace_id": "t"}
MSG = [{"role": "user", "content": "hi", "level": "public"}]
REQUESTS = (GenerateRequest, DecideRequest, EmbedRequest, TranscribeRequest, SpeakRequest,  # noqa: F405
            ReadImageRequest)  # noqa: F405

ARGS = {
    "generate": lambda: (GenerateRequest(task="dalila.route", messages=MSG),),  # noqa: F405
    "stream": lambda: (GenerateRequest(task="dalila.route", messages=MSG),),  # noqa: F405
    "decide": lambda: (DecideRequest(task="dalila.route", messages=MSG, options=["a", "b"]),),  # noqa: F405
    "embed": lambda: (EmbedRequest(task="proc.embed", texts=["x"]),),  # noqa: F405
    "transcribe": lambda: (TranscribeRequest(task="dalila.stt", audio=b"x", mime_type="audio/wav"),),  # noqa: F405
    "speak": lambda: (SpeakRequest(task="dalila.tts", text="x", language="fr"),),  # noqa: F405
    "read_image": lambda: (ReadImageRequest(  # noqa: F405
        task="ocr.read_page", image=b"\x89PNG\r\n\x1a\nx", mime_type="image/png", languages=("fra",)),),
    "list_tasks": lambda: (),
    "list_models": lambda: (),
}


def _decision(probabilities, choice="a"):
    return Decision(task="proc.pick", choice=choice, probabilities=probabilities, usage=USAGE)  # noqa: F405


def _model(provider, clearance, operations=("generate",)):
    return ModelSpec(id="m", provider=provider, name="n", clearance=clearance, operations=list(operations))  # noqa: F405


def test_health_is_ok_and_lists_not_built():
    from kernel.config import InferenceSettings, Settings
    from modules.inference.runtime import build_runtime, shutdown, use_runtime

    rt = build_runtime(Settings(_env_file=None, inference=InferenceSettings(_env_file=None, meter="memory",
                                                                             cache_enabled=False)))
    try:
        with use_runtime(rt):
            h = contract.health()
    finally:
        shutdown(rt)
    assert h.module == "inference" and h.status == "ok" and h.db_schema == 'inference'
    assert h.details["not_built"] == []
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


@pytest.mark.parametrize("name", ["dalila.route", "proc.legal_qa"])
def test_task_names_are_dotted(name):
    assert EmbedRequest(task=name, texts=["x"]).task == name  # noqa: F405


@pytest.mark.parametrize("name", ["", "legal_qa", "Proc.qa", "proc.", ".qa", "proc.legal.qa", "gpt-4o"])
def test_bad_task_names_rejected(name):
    with pytest.raises(ValidationError):
        EmbedRequest(task=name, texts=["x"])  # noqa: F405


@pytest.mark.parametrize("cls", REQUESTS)
def test_requests_name_no_model(cls):
    assert "model" not in cls.model_fields and "provider" not in cls.model_fields


def test_unlabelled_message_makes_the_call_confidential():
    def req(*levels):
        return GenerateRequest(  # noqa: F405
            task="a.b", messages=[{"role": "user", "content": "x", "level": lv} for lv in levels])
    assert req("public", "public").data_level() == "public"
    assert req("public", None).data_level() == "confidential"
    assert req("public", "personal").data_level() == "personal"
    for cls, kw in ((EmbedRequest, {"texts": ["x"]}),  # noqa: F405
                    (TranscribeRequest, {"audio": b"x", "mime_type": "audio/wav"}),  # noqa: F405
                    (SpeakRequest, {"text": "x", "language": "fr"})):  # noqa: F405
        assert cls(task="a.b", **kw).data_level() == "confidential"
        assert cls(task="a.b", level="public", **kw).data_level() == "public"


def test_payloads_cannot_be_empty():
    with pytest.raises(ValidationError):
        EmbedRequest(task="a.b", texts=[])  # noqa: F405
    with pytest.raises(ValidationError):
        TranscribeRequest(task="a.b", audio=b"", mime_type="audio/wav")  # noqa: F405
    with pytest.raises(ValidationError):
        SpeakRequest(task="a.b", text="", language="fr")  # noqa: F405
    EmbedRequest(task="a.b", texts=["x"])  # noqa: F405
    TranscribeRequest(task="a.b", audio=b"x", mime_type="audio/wav")  # noqa: F405
    SpeakRequest(task="a.b", text="x", language="fr")  # noqa: F405


@pytest.mark.parametrize("field,value", [
    ("input_tokens", -1), ("output_tokens", -1), ("cost_usd", -0.01), ("latency_ms", -1)])
def test_usage_counters_are_non_negative(field, value):
    with pytest.raises(ValidationError):
        CallUsage(**{**USAGE, field: value})  # noqa: F405
    CallUsage(**{**USAGE, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "latency_ms": 0})  # noqa: F405


def test_decide_needs_two_distinct_options():
    def req(options):
        return DecideRequest(task="a.b", messages=MSG, options=options)  # noqa: F405
    with pytest.raises(ValidationError):
        req(["a"])
    req(["a", "b"])
    with pytest.raises(ValidationError):
        req(["a", "a"])
    with pytest.raises(ValidationError):
        req(["a", "  "])


def test_decision_probabilities():
    _decision({"a": 0.5, "b": 0.5})
    _decision({"a": 1.0, "b": 0.0})
    _decision({"a": 0.5 + 5e-7, "b": 0.5})
    _decision({"a": 0.5 - 5e-7, "b": 0.5})
    for bad in ({"a": 0.51, "b": 0.5}, {"a": 0.49, "b": 0.5}, {"a": 1.5, "b": -0.5}, {"a": 0.0, "b": 1.5}):
        with pytest.raises(ValidationError):
            _decision(bad)
    with pytest.raises(ValidationError):
        _decision({"a": 0.5, "b": 0.5}, choice="c")


def test_generation_bounds():
    def req(**kw):
        return GenerateRequest(task="a.b", messages=MSG, **kw)  # noqa: F405
    with pytest.raises(ValidationError):
        req(max_tokens=0)
    req(max_tokens=1)
    req(temperature=0)
    req(temperature=2)
    for t in (-0.01, 2.01):
        with pytest.raises(ValidationError):
            req(temperature=t)
    with pytest.raises(ValidationError):
        GenerateRequest(task="a.b", messages=[])  # noqa: F405


def test_stream_usage_only_on_last_chunk():
    with pytest.raises(ValidationError):
        StreamChunk(task="a.b", index=0, text="x", done=False, usage=USAGE)  # noqa: F405
    StreamChunk(task="a.b", index=1, text="", done=True, usage=USAGE)  # noqa: F405
    StreamChunk(task="a.b", index=0, text="x")  # noqa: F405


def test_model_clearance_cannot_be_personal():
    with pytest.raises(ValidationError):
        _model("ollama", "personal")
    _model("ollama", "internal")
    with pytest.raises(ValidationError):
        _model("ollama", "internal", operations=())


@pytest.mark.parametrize("provider", [p for p in get_args(Provider) if p not in LOCAL_PROVIDERS])  # noqa: F405
def test_external_models_never_cleared_for_confidential(provider):
    with pytest.raises(ValidationError):
        _model(provider, "confidential")
    _model(provider, "internal")
    _model(provider, "public")


def test_local_models_can_be_cleared_for_confidential():
    assert LOCAL_PROVIDERS == {"ollama", "fake"}  # noqa: F405
    for provider in LOCAL_PROVIDERS:  # noqa: F405
        _model(provider, "confidential")


def test_task_spec_fallbacks():
    def spec(model, fallbacks):
        return TaskSpec(task="a.b", operation="generate", priority="live", model=model, fallbacks=fallbacks)  # noqa: F405
    spec("m1", ["m2", "m3"])
    with pytest.raises(ValidationError):
        spec("m1", ["m1"])
    with pytest.raises(ValidationError):
        spec("m1", ["m2", "m2"])


def test_data_levels_exposed():
    assert get_args(contract.DataLevel) == ("public", "internal", "confidential", "personal")


def test_policy_blocked_carries_its_reason():
    e = PolicyBlocked("a.b", "confidential", "internal")  # noqa: F405
    assert (e.task, e.level, e.clearance) == ("a.b", "confidential", "internal")
    assert isinstance(e, InferenceError)  # noqa: F405


def test_decide_unlabelled_options_make_the_call_confidential():
    def req(options_level=None, level="public"):
        msgs = [{"role": "user", "content": "x", "level": level}]
        return DecideRequest(task="a.b", messages=msgs, options=["a", "b"], options_level=options_level)  # noqa: F405
    assert req().data_level() == "confidential"
    assert req("public").data_level() == "public"
    assert req("internal").data_level() == "internal"
    assert req("public", level="internal").data_level() == "internal"
    assert req("personal").data_level() == "personal"


def test_decide_refuses_27_options_accepts_26():
    def req(n):
        return DecideRequest(task="a.b", messages=MSG, options=[f"o{i}" for i in range(n)])  # noqa: F405
    assert len(req(26).options) == 26
    with pytest.raises(ValidationError):
        req(27)


def test_decision_method_defaults_to_verbalized():
    assert _decision({"a": 0.5, "b": 0.5}).method == "verbalized"
    d = Decision(task="a.b", choice="a", probabilities={"a": 1.0}, usage=USAGE, method="logprobs")  # noqa: F405
    assert d.method == "logprobs"
    with pytest.raises(ValidationError):
        Decision(task="a.b", choice="a", probabilities={"a": 1.0}, usage=USAGE, method="guess")  # noqa: F405


def test_operation_mismatch_and_stream_interrupted_are_inference_errors():
    assert issubclass(OperationMismatch, InferenceError)  # noqa: F405
    assert issubclass(StreamInterrupted, InferenceError)  # noqa: F405


def test_known_values_hidden_from_repr_and_validation_errors():
    marker = "Societe Fictive Marker-Zeta"
    known = KnownValues(scope="scope-marker-zeta", bidders=[marker], persons=["Personne Fictive Zeta"],  # noqa: F405
                        references=["REF-FICTIVE-ZETA"])
    assert not known.is_empty() and KnownValues().is_empty()  # noqa: F405
    request = GenerateRequest(task="dalila.route", messages=MSG, known=known)  # noqa: F405
    for text in (repr(known), str(known), repr(request), str(request)):
        for hidden in (marker, "Personne Fictive Zeta", "REF-FICTIVE-ZETA", "scope-marker-zeta"):
            assert hidden not in text
    for build in (
        lambda: KnownValues(scope="", bidders=[marker]),  # noqa: F405
        lambda: KnownValues(scope="x" * 201, bidders=[marker]),  # noqa: F405
        lambda: KnownValues(bidders=[marker, 5]),  # noqa: F405
        lambda: GenerateRequest(task="dalila.route", messages=MSG, max_tokens=0,  # noqa: F405
                                known={"bidders": [marker], "persons": "Personne Fictive Zeta"}),
        lambda: EmbedRequest(task="proc.embed", texts=["x"], known={"references": [["REF-FICTIVE-ZETA"]]}),  # noqa: F405
        lambda: DecideRequest.model_validate({"task": "dalila.route", "messages": MSG, "options": ["a"],  # noqa: F405
                                              "known": {"bidders": [marker], "scope": ""}}),
    ):
        with pytest.raises(ValidationError) as exc:
            build()
        shown = " ".join((str(exc.value), repr(exc.value), str(exc.value.errors()), exc.value.json()))
        for hidden in (marker, "Personne Fictive Zeta", "REF-FICTIVE-ZETA"):
            assert hidden not in shown


def test_known_defaults_to_none_and_task_spec_pseudonymise_defaults_false():
    assert GenerateRequest(task="dalila.route", messages=MSG).known is None  # noqa: F405
    assert DecideRequest(task="dalila.route", messages=MSG, options=["a", "b"]).known is None  # noqa: F405
    assert EmbedRequest(task="proc.embed", texts=["x"]).known is None  # noqa: F405
    spec = TaskSpec(task="dalila.route", operation="generate", priority="live", model="m")  # noqa: F405
    assert spec.pseudonymise is False


def test_new_error_kinds_are_not_retryable():
    from modules.inference.adapters.base import RETRYABLE, ErrorKind, ProviderError

    new = ("scan_refused", "guard_refused", "guard_unavailable", "guard_skipped", "unsupported")
    assert set(new) <= set(get_args(ErrorKind))
    for kind in new:
        assert kind not in RETRYABLE
        assert ProviderError(kind).retryable is False
