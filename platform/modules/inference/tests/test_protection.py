"""Protection pipeline: scan on what is sent, pre-flight, runner bounds, egress record, restore.

Guards is reached through the in-memory doubles of `guards_double`; redaction and scanning are the
real pure functions of the guards contract. Fake values only: CIN `00000000`, bidder
`Societe Fictive Omega`, amount `9999 DT`.
"""
import threading
import time
import traceback

import pytest

from kernel.config import InferenceSettings, Settings
from modules.guards.contract import (
    GuardsRefused,
    GuardsUnavailable,
    OutboundScan,
    OutboundScanRequest,
    scan_outbound,
)
from modules.inference.adapters.base import Budget, ChatMessage, ProviderError
from modules.inference.contract import DecideRequest, EmbedRequest, GenerateRequest, KnownValues, Message, TaskSpec
from modules.inference.decisions import instruction, labels
from modules.inference.protection import (
    FINDING_REASONS,
    Built,
    CallProtection,
    ContractGuards,
    GuardRunner,
    Preflight,
    declared_level,
    has_failure_code,
    is_local_destination,
    request_sources,
    scan_set,
)
from modules.inference.runtime import build_runtime, shutdown
from modules.inference.tests.guards_double import MemoryGuards, SpyGuards
from modules.inference.tests.helpers import fake_model, http_model, write_registry

CIN = "00000000"
BIDDER = "Societe Fictive Omega"
AMOUNT = "9999 DT"
CALL_S = 1.5
ATTEMPT_S = 0.6


def _registry(tmp_path):
    models = [
        http_model("ext1", decide_mode="logprobs"),
        http_model("ext2", decide_mode="verbalized"),
        fake_model("loc"),
        http_model("oll", provider="ollama", clearance="confidential"),
    ]
    tasks = [{"task": "proc.t", "operation": "generate", "priority": "live", "model": "ext1",
              "fallbacks": ["ext2", "loc", "oll"]}]
    return write_registry(tmp_path, models, tasks)


class Env:
    """A runtime with a guards port and a runner installed (the way the service unit will hold them)."""

    def __init__(self, tmp_path, guards, *, workers=2, timeout_s=1.0, breaker_s=30.0, ollama_url="http://127.0.0.1:1"):
        inf = InferenceSettings(_env_file=None, registry_file=_registry(tmp_path), allow_fake=True,
                                cache_enabled=False, meter="off", ollama_base_url=ollama_url)
        self.rt = build_runtime(Settings(_env_file=None, inference=inf))
        self.guards = guards
        self.rt.guard_runner.close()  # build_runtime already built both lanes; do not leak them
        self.rt.scan_runner.close()
        self.runner = GuardRunner(workers, timeout_s, breaker_s)
        self.scan_runner = GuardRunner(workers, timeout_s, breaker_s)
        self.rt.guards = guards
        self.rt.guard_runner = self.runner
        self.rt.scan_runner = self.scan_runner

    def model(self, model_id):
        return next(m for m in self.rt.registry.chain("proc.t") if m.id == model_id)

    def cp(self, request, operation="generate", *, pseudonymise=False, level="public", call_s=CALL_S):
        spec = TaskSpec(task="proc.t", operation="generate", priority="live", model="ext1",
                        pseudonymise=pseudonymise)
        return CallProtection(self.rt, spec, request, operation, level, "trace-1", self.rt.clock() + call_s)

    def budget(self, attempt_s=ATTEMPT_S):
        return Budget(connect_s=0.3, read_s=0.3, deadline=self.rt.clock() + attempt_s)

    def close(self):
        self.guards.release.set()
        self.runner.close()
        self.scan_runner.close()
        shutdown(self.rt)


@pytest.fixture
def env(tmp_path):
    made = []

    def make(guards=None, **kw):
        e = Env(tmp_path, guards if guards is not None else SpyGuards(), **kw)
        made.append(e)
        return e

    yield make
    for e in made:
        e.close()


# -- request and builder helpers (the shape the service passes) ----------------------------------


def msgs(*contents):
    return [Message(role="user", content=c, level="public") for c in contents]


def gen(*contents, known=None):
    return GenerateRequest(task="proc.t", messages=msgs(*contents), known=known)


def dec(contents, options, known=None):
    return DecideRequest(task="proc.t", messages=msgs(*contents), options=options, options_level="public",
                         known=known)


def emb(*texts, known=None):
    return EmbedRequest(task="proc.t", texts=list(texts), level="public", known=known)


def builder(request, operation):
    """What the service passes: transformed sources in, the exact outbound object and strings out."""
    if operation == "embed":
        def build_embed(entry, sources):
            texts = list(sources)
            return Built(outbound=texts, wire=tuple(texts))
        return build_embed
    n = len(request.messages)

    def build_chat(entry, sources):
        out = [ChatMessage.model_construct(role=m.role, content=c) for m, c in zip(request.messages, sources[:n])]
        option_lines, sent_options = (), None
        if operation == "decide":
            sent_options = tuple(sources[n:])
            instr = instruction(list(sent_options), entry.decide_mode or "verbalized")
            out.append(ChatMessage.model_construct(role="user", content=instr))
            option_lines = tuple(f"[{lbl}] {o}" for lbl, o in zip(labels(len(sent_options)), sent_options))
        return Built(outbound=out, wire=tuple(m.content for m in out), option_lines=option_lines,
                     sent_options=sent_options)

    return build_chat


def prepared(env_, request, operation="generate", model="ext1", **kw):
    cp = env_.cp(request, operation, **kw)
    build = builder(request, operation)
    pf = cp.preflight([env_.model(model)], build)
    assert pf is not None and pf.failed_kind is None
    return cp, cp.prepare(env_.model(model), env_.budget(), build)


def refused_kind(env_, request, operation="generate", model="ext1", **kw):
    cp = env_.cp(request, operation, **kw)
    build = builder(request, operation)
    pf = cp.preflight([env_.model(model)], build)
    assert pf is not None and pf.failed_kind is None
    with pytest.raises(ProviderError) as info:
        cp.prepare(env_.model(model), env_.budget(), build)
    return info.value.kind


def refused_kind_or_none(env_, request, operation="generate", model="ext1"):
    cp = env_.cp(request, operation)
    build = builder(request, operation)
    pf = cp.preflight([env_.model(model)], build)
    try:
        cp.prepare(env_.model(model), env_.budget(), build)
    except ProviderError as exc:
        return exc.kind
    return pf.failed_kind


def clean(text, **known):
    result = scan_outbound(OutboundScanRequest(text=text, task="proc.t", model="m1", clearance="internal",
                                               level="public", **known))
    return result.allowed and not result.findings


# -- locality, helpers ---------------------------------------------------------------------------


def test_local_destination_predicate(env):
    e = env()
    assert is_local_destination(e.rt, e.model("oll"))  # ollama at 127.0.0.1
    assert is_local_destination(e.rt, e.model("loc"))  # fake
    assert not is_local_destination(e.rt, e.model("ext1"))  # lunaroute, whatever its address
    remote = env(ollama_url="https://ollama.example.test")
    assert not is_local_destination(remote.rt, remote.model("oll"))
    loopback_lunaroute = env()
    loopback_lunaroute.rt.base_urls["lunaroute"] = "http://127.0.0.1:9"
    assert not is_local_destination(loopback_lunaroute.rt, loopback_lunaroute.model("ext1"))


def test_scan_set_contains_each_string_and_both_joins():
    assert scan_set(("a",), (), ("a",)) == ("a",)  # one element: the joins are not repeated
    assert scan_set(("a", "b"), (), ("a", "b")) == ("a", "b", "a b", "ab")
    assert scan_set(("x", "y", "z"), ("[A] p",), ("s",)) == ("x", "y", "z", "[A] p", "s", "x y z", "xyz")
    assert scan_set((), (), ()) == ("", )  # empty request: the empty join, once
    # decide: the options as sent, with no label, joined with a space and joined with nothing
    assert scan_set(("q", "[A] 00\n[B] 00"), ("[A] 00", "[B] 00"), ("q", "00", "00"), ("00", "00")) == (
        "q", "[A] 00\n[B] 00", "[A] 00", "[B] 00", "00", "q [A] 00\n[B] 00", "q[A] 00\n[B] 00", "00 00", "0000")
    assert scan_set(("a",), (), ("a",), ("a",)) == ("a",)  # an option equal to a wire string is not repeated
    assert scan_set(("a",), (), ("a",), None) == scan_set(("a",), (), ("a",), ())


def test_failure_codes_are_not_findings():
    assert FINDING_REASONS == {"level_above_clearance", "personal_data_found"}
    ok = OutboundScan(allowed=False, level="personal", reasons=["personal_data_found", "level_above_clearance"])
    assert not has_failure_code(ok)
    for code in ("input_too_large", "input_too_complex", "scanner_error", "known_values_over_limit"):
        assert has_failure_code(OutboundScan(allowed=False, level="public", reasons=[code]))
        assert has_failure_code(OutboundScan(allowed=False, level="personal", reasons=["personal_data_found", code]))
    assert not has_failure_code(OutboundScan(allowed=True, level="public"))


@pytest.mark.parametrize("level,pseudonymising,expected", [
    ("public", True, "internal"), ("internal", True, "internal"), ("confidential", True, "confidential"),
    ("personal", True, "personal"), ("public", False, "public"), ("internal", False, "internal"),
    ("confidential", False, "confidential"),
])
def test_declared_level_floor_is_internal(level, pseudonymising, expected):
    assert declared_level(level, pseudonymising) == expected


def test_request_sources_order():
    assert request_sources(dec(["m1", "m2"], ["o1", "o2"])) == ("m1", "m2", "o1", "o2")
    assert request_sources(gen("m1")) == ("m1",)
    assert request_sources(emb("t1", "t2")) == ("t1", "t2")


def test_contract_guards_delegates_to_the_contract():
    port = ContractGuards()
    assert "[CIN]" in port.redact(f"id {CIN}", []).text
    assert port.scan(OutboundScanRequest(text="hello", task="proc.t", model="m1", clearance="internal",
                                         level="public")).allowed


# -- redaction, pre-flight, equality -------------------------------------------------------------


def test_redaction_applies_to_every_source(env):
    e = env()
    request = dec([f"system note {CIN}", "ask"], [f"first {CIN}", "second"])
    cp, p = prepared(e, request, "decide")
    assert all(CIN not in s for s in p.wire)
    assert all(CIN not in m.content for m in p.outbound)
    assert "[CIN]" in p.wire[0] and "[CIN]" in p.sent_options[0]
    assert p.wire[-1].startswith("Choose exactly one of the following options.")  # template intact
    assert p.wire[-1] == instruction(list(p.sent_options), "logprobs")
    assert p.replaced == 2


def test_prepared_wire_objects_are_the_scanned_strings(env):
    e = env(SpyGuards())
    cp, p = prepared(e, dec(["context"], ["alpha", "beta"]), "decide")
    for string, message in zip(p.wire, p.outbound):
        assert string is message.content  # what the adapter gets is what was scanned
        assert string in p.scanned
    assert e.guards.scanned[-len(p.scanned):] == list(p.scanned)


@pytest.mark.parametrize("kind", ["embed", "decide"])
@pytest.mark.parametrize("value", ["digits", "amount", "known-name"])
def test_split_values_are_refused(env, kind, value):
    parts, known = {
        "digits": (["0000", "0000"], {}),
        "amount": (["9999", "DT"], {}),
        "known-name": (["Societe Fictive", "Omega"], {"known_bidders": [BIDDER]}),
    }[value]
    kv = KnownValues(bidders=[BIDDER]) if known else None
    if kind == "embed":
        request, operation = emb(*parts, known=kv), "embed"
    else:  # the value is split across two messages sent one after the other
        request, operation = dec(parts, ["alpha", "beta"], known=kv), "decide"
    for text in request_sources(request):
        assert clean(text, **known)  # each caller string alone is clean
    build = builder(request, operation)
    for text in build(env().model("ext1"), request_sources(request)).wire:
        assert clean(text, **known)  # and so is each string sent
    assert refused_kind(env(), request, operation) == "scan_refused"


SPLIT_OPTIONS = {
    "digits": (["0000", "0000x"], {}),
    "amount": (["9999", "DT"], {}),
    "known-name": (["Societe Fictive", "Omega"], {"known_bidders": [BIDDER]}),
}


@pytest.mark.parametrize("model", ["ext1", "ext2"])
@pytest.mark.parametrize("value", list(SPLIT_OPTIONS))
def test_value_split_across_options_is_refused(env, value, model):
    options, known = SPLIT_OPTIONS[value]
    kv = KnownValues(bidders=[BIDDER]) if known else None
    request = dec(["Quel choix?"], options, known=kv)
    for text in request_sources(request):
        assert clean(text, **known)  # each caller string alone is clean
    for text in builder(request, "decide")(env().model(model), request_sources(request)).wire:
        assert clean(text, **known)  # and so is each string sent: the labels break the pattern
    assert refused_kind(env(), request, "decide", model) == "scan_refused"
    e = env(SpyGuards())  # the pre-flight sees the same thing, so the destination is dropped at once
    cp = e.cp(request, "decide")
    pf = cp.preflight([e.model(model)], builder(request, "decide"))
    assert pf.failed_kind is None and pf.screen_level != "public"


@pytest.mark.parametrize("options", [
    ["oui", "non"], ["1", "2", "3"], ["10", "20"], ["Oui", "Non"],
    ["Option A", "Option B", "Option C"], ["lot 1", "lot 2"], ["Tunis", "Sfax", "Sousse"],
], ids=lambda o: "-".join(o))
def test_ordinary_options_are_not_refused_by_the_join(env, options):
    assert not refused_kind_or_none(env(), dec(["Quel choix?"], options), "decide")


@pytest.mark.parametrize("case", ["decide-logprobs", "decide-verbalized", "generate-system"])
def test_value_spanning_sent_messages_is_refused(env, case):
    known = KnownValues(bidders=["Societe Fictive Choose"])
    kn = {"known_bidders": ["Societe Fictive Choose"]}
    if case == "generate-system":
        request = GenerateRequest(task="proc.t", known=known, messages=[
            Message(role="system", content="You help. Societe Fictive", level="public"),
            Message(role="user", content="Choose a day", level="public")])
        operation, model = "generate", "ext1"
    else:
        request = dec(["Context for Societe Fictive"], ["alpha", "beta"], known=known)
        operation, model = "decide", "ext1" if case == "decide-logprobs" else "ext2"
    for text in request_sources(request):
        assert clean(text, **kn)
    assert refused_kind(env(), request, operation, model) == "scan_refused"


@pytest.mark.parametrize("mode", ["logprobs", "verbalized"])
def test_label_lines_carry_no_finding(mode):
    options = [f"{chr(65 + i)}word" for i in range(26)]  # one capitalised word per letter
    text = instruction(options, mode)
    lines = [f"[{lbl}] {o}" for lbl, o in zip(labels(26), options)]
    for string in [*lines, text]:
        result = scan_outbound(OutboundScanRequest(text=string, task="proc.t", model="m1",
                                                   clearance="internal", level="public"))
        assert result.allowed and not result.findings and result.level == "public"


@pytest.mark.parametrize("mode,model", [("logprobs", "ext1"), ("verbalized", "ext2")])
def test_screen_equals_sent_scan_on_13_capitalised_options(env, mode, model):
    e = env(SpyGuards())
    request = dec(["Pick one"], [f"Option{chr(65 + i)}" for i in range(13)])
    cp = e.cp(request, "decide")
    build = builder(request, "decide")
    pf = cp.preflight([e.model(model)], build)
    screened = list(e.guards.scanned)
    p = cp.prepare(e.model(model), e.budget(), build)
    sent = e.guards.scanned[len(screened):]
    assert sent == screened  # string for string, nothing replaced
    assert pf.screen_level == p.level == "public"
    assert all(scan_outbound(r).allowed for r in e.guards.scan_requests)


@pytest.mark.parametrize("code", ["input_too_large", "input_too_complex", "scanner_error",
                                  "known_values_over_limit"])
def test_screen_failure_code_fails_preflight(env, code):
    e = env()
    e.guards.scan_failure_codes = [[code]]
    request = gen("hello")
    pf = e.cp(request).preflight([e.model("ext1")], builder(request, "generate"))
    assert pf.failed_kind == "guard_refused"


def test_findings_only_do_not_fail_preflight(env):
    e = env()
    request = gen(f"total {AMOUNT}")
    pf = e.cp(request).preflight([e.model("ext1")], builder(request, "generate"))
    assert pf.failed_kind is None and pf.screen_level == "confidential"


def test_screen_level_rises_for_amount_and_personal(env):
    e = env()
    for text, level in (("nothing here", "public"), (f"total {AMOUNT}", "confidential"), (f"id {CIN}", "personal")):
        request = gen(text)
        pf = e.cp(request).preflight([e.model("ext1")], builder(request, "generate"))
        assert pf.screen_level == level


def test_preflight_is_none_when_every_model_is_local(env):
    e = env(SpyGuards())
    request = gen(f"id {CIN}")
    cp = e.cp(request)
    assert cp.preflight([e.model("loc"), e.model("oll")], builder(request, "generate")) is None
    assert sum(e.guards.calls.values()) == 0
    assert [m.id for m in cp.eligible_after(None, [e.model("loc"), e.model("ext1")])] == ["loc", "ext1"]


def test_screen_runs_once_per_distinct_outbound_set(env):
    e = env(SpyGuards())
    request = gen("hello")
    cp = e.cp(request)
    cp.preflight([e.model("ext1"), e.model("ext2")], builder(request, "generate"))
    assert e.guards.scanned == ["hello"]  # both models build the same strings: one screen


@pytest.mark.parametrize("case", ["timeout", "busy", "breaker", "redaction_refused", "limit_zero"])
def test_preflight_failure_kinds(env, case):
    e = env(SpyGuards(), workers=1, timeout_s=0.2)
    request = gen("hello")
    build = builder(request, "generate")
    call_s = CALL_S
    release = threading.Event()
    if case == "timeout":
        e.guards.hang_redact_s = 5.0
    elif case == "busy":
        started = threading.Event()
        threading.Thread(target=lambda: e.scan_runner.run(lambda: (started.set(), release.wait(3)),
                                                     call_deadline=e.rt.clock() + 60), daemon=True).start()
        assert started.wait(2)
    elif case == "breaker":
        with pytest.raises(ProviderError):
            e.scan_runner.run(lambda: (_ for _ in ()).throw(GuardsUnavailable("x")), call_deadline=e.rt.clock() + 60)
    elif case == "redaction_refused":
        e.guards.refuse_redact = True
    else:
        call_s = 0.0
    before = e.guards.calls["redact"]
    pf = e.cp(request, call_s=call_s).preflight([e.model("ext1")], build)
    release.set()
    assert isinstance(pf, Preflight)
    assert pf.failed_kind == ("guard_refused" if case == "redaction_refused" else "guard_unavailable")
    if case in ("busy", "breaker", "limit_zero"):
        assert e.guards.calls["redact"] == before  # guards was not called


@pytest.mark.parametrize("error", [RuntimeError, ValueError, KeyError, ProviderError])
def test_preflight_fails_closed_when_the_builder_raises(env, error):
    e = env(SpyGuards())
    request = gen("hello")
    good = builder(request, "generate")

    def broken(entry, sources):
        if sources != request_sources(request):
            return good(entry, sources)
        raise error("boom") if error is not ProviderError else ProviderError("guard_unavailable")

    cp = e.cp(request)
    chain = [e.model("ext1"), e.model("loc")]
    pf = cp.preflight(chain, broken)
    assert isinstance(pf, Preflight) and pf.failed_kind in ("guard_refused", "guard_unavailable")
    assert [m.id for m in cp.eligible_after(pf, chain)] == ["loc"]
    assert not cp.cache_allowed(pf, "generate", 0.0)
    with pytest.raises(ProviderError):  # and nothing can then be prepared for a non-local model
        cp.prepare(e.model("ext1"), e.budget(), good)
    assert e.guards.scanned == [] and e.guards.records == []


def test_eligible_after_drops_external_models_on_failure(env):
    e = env()
    cp = e.cp(gen("x"))
    chain = [e.model("ext1"), e.model("loc"), e.model("ext2"), e.model("oll")]
    assert [m.id for m in cp.eligible_after(Preflight(failed_kind="guard_unavailable"), chain)] == ["loc", "oll"]
    assert [m.id for m in cp.eligible_after(Preflight(screen_level="public"), chain)] == [m.id for m in chain]


def test_cache_allowed_rule(env):
    e = env()
    ok = Preflight(screen_level="public")
    plain = e.cp(gen("x"))
    assert plain.cache_allowed(None, "generate", 0.0)  # all local: the gate level decides
    assert not plain.cache_allowed(None, "generate", 0.7)
    assert not e.cp(gen("x"), level="confidential").cache_allowed(None, "generate", 0.0)
    assert plain.cache_allowed(ok, "generate", 0.0)
    assert plain.cache_allowed(ok, "decide", None) and plain.cache_allowed(ok, "embed", None)
    assert not plain.cache_allowed(ok, "generate", 0.7)
    assert not plain.cache_allowed(ok, "stream", 0.0)
    assert plain.cache_allowed(Preflight(screen_level="internal"), "decide", None)
    for level in ("confidential", "personal"):
        assert not plain.cache_allowed(Preflight(screen_level=level), "decide", None)
    assert not plain.cache_allowed(Preflight(failed_kind="guard_unavailable"), "decide", None)
    assert not plain.cache_allowed(Preflight(screen_level="public", removed=1), "decide", None)
    assert not e.cp(gen("x"), pseudonymise=True).cache_allowed(ok, "decide", None)
    with_known = e.cp(gen("x", known=KnownValues(bidders=[BIDDER])))
    assert not with_known.cache_allowed(ok, "decide", None)
    assert e.cp(gen("x", known=KnownValues(scope="s"))).cache_allowed(ok, "decide", None)  # a scope is no value


def test_cache_is_off_for_a_text_the_screen_raises(env):
    e = env()
    request = gen(f"total {AMOUNT}")
    cp = e.cp(request)
    pf = cp.preflight([e.model("ext1")], builder(request, "generate"))
    assert not cp.cache_allowed(pf, "generate", 0.0)
    clean_request = gen("hello")
    cp2 = e.cp(clean_request)
    pf2 = cp2.preflight([e.model("ext1")], builder(clean_request, "generate"))
    assert cp2.cache_allowed(pf2, "generate", 0.0)
    redacted_request = gen(f"id {CIN}")
    cp3 = e.cp(redacted_request)
    pf3 = cp3.preflight([e.model("ext1")], builder(redacted_request, "generate"))
    assert pf3.removed == 1 and not cp3.cache_allowed(pf3, "generate", 0.0)


# -- per-model scan, declared level --------------------------------------------------------------


def test_amount_without_pseudonymisation_is_scan_refused(env):
    e = env()
    request = gen(f"total {AMOUNT}")
    cp = e.cp(request)
    build = builder(request, "generate")
    cp.preflight([e.model("ext1")], build)
    with pytest.raises(ProviderError) as info:
        cp.prepare(e.model("ext1"), e.budget(), build)
    assert info.value.kind == "scan_refused" and not info.value.retryable
    assert cp.refusal() == ("confidential", "internal")
    assert not e.scan_runner.breaker_open() and not e.runner.breaker_open()
    assert cp.cache_write_allowed()


def test_amount_with_pseudonymisation_is_allowed_and_counted(env):
    e = env(SpyGuards(amounts=(AMOUNT,)))
    request = gen(f"total {AMOUNT} for {BIDDER}", known=KnownValues(bidders=[BIDDER], scope="tender-x"))
    cp, p = prepared(e, request, pseudonymise=True)
    assert AMOUNT not in p.wire[0] and BIDDER not in p.wire[0]
    assert "[AMOUNT_A]" in p.wire[0] and "[BIDDER_A]" in p.wire[0]
    assert p.replaced == 2 and p.level == "internal"  # P1: never below internal
    assert p.mapping_id is not None and len(p.issued) == 1
    assert cp.refusal() is None


def test_pseudonymised_text_never_lowers_the_level(env):
    e = env(SpyGuards())
    request = gen("hello")
    cp, p = prepared(e, request, pseudonymise=True)
    assert e.guards.scan_requests[-1].level == "internal"
    cp2, p2 = prepared(e, gen("hello"), pseudonymise=False)
    assert e.guards.scan_requests[-1].level == "public"


def test_bidder_name_only_detected_when_known(env):
    request_text = f"offer from {BIDDER}"
    assert refused_kind(env(), gen(request_text, known=KnownValues(bidders=[BIDDER]))) == "scan_refused"
    cp, p = prepared(env(), gen(request_text))  # unknown: nothing to recognise
    assert p.level == "public"


def test_prepare_is_memoised_per_model(env):
    e = env(SpyGuards())
    request = gen("hello")
    cp = e.cp(request)
    build = builder(request, "generate")
    cp.preflight([e.model("ext1")], build)
    first = cp.prepare(e.model("ext1"), e.budget(), build)
    scans = e.guards.calls["scan"]
    assert cp.prepare(e.model("ext1"), e.budget(), build) is first
    assert e.guards.calls["scan"] == scans


def test_refused_model_is_memoised_and_not_prepared_again(env):
    e = env(SpyGuards())
    request = gen(f"total {AMOUNT}")
    build = builder(request, "generate")
    built = []

    def counting(entry, sources):
        built.append(entry.id)
        return build(entry, sources)

    cp = e.cp(request)
    cp.preflight([e.model("ext1")], counting)
    after_preflight = len(built)
    for _ in range(2):
        with pytest.raises(ProviderError) as info:
            cp.prepare(e.model("ext1"), e.budget(), counting)
        assert info.value.kind == "scan_refused"
    assert len(built) == after_preflight + 1  # built once for the first refusal, not again on the retry
    scans = e.guards.calls["scan"]
    with pytest.raises(ProviderError):
        cp.prepare(e.model("ext1"), e.budget(), counting)
    assert e.guards.calls["scan"] == scans and len(built) == after_preflight + 1


def test_replaced_count_of_a_pseudonymising_task_includes_redactions(env):
    e = env(SpyGuards())
    request = gen(f"client {CIN} chez {BIDDER}", known=KnownValues(bidders=[BIDDER]))
    cp, p = prepared(e, request, pseudonymise=True)
    assert p.replaced == 2  # one redaction (the identifier) and one pseudonym (the bidder)
    plain_cp, plain = prepared(env(SpyGuards()), gen(f"client {CIN}"))
    assert plain.replaced == 1


def test_in_chain_failure_code_skips_later_external_models(env):
    e = env(SpyGuards())
    request = gen("hello")
    cp = e.cp(request)
    build = builder(request, "generate")
    cp.preflight([e.model("ext1"), e.model("ext2")], build)
    e.guards.scan_failure_codes = [["scanner_error"]]
    with pytest.raises(ProviderError) as first:
        cp.prepare(e.model("ext1"), e.budget(), build)
    assert first.value.kind == "guard_refused"
    assert cp.in_chain_failed and not cp.cache_write_allowed()
    calls = dict(e.guards.calls)
    with pytest.raises(ProviderError) as second:
        cp.prepare(e.model("ext2"), e.budget(), build)
    assert second.value.kind == "guard_skipped"
    assert dict(e.guards.calls) == calls  # guards was not called
    assert cp.refusal() is None


# -- egress record -------------------------------------------------------------------------------


def test_record_is_written_before_the_send_with_a_digest_only(env):
    e = env(SpyGuards())
    request = gen(f"hello {BIDDER}", known=KnownValues(bidders=[BIDDER]))
    cp, p = prepared(e, request, pseudonymise=True)
    sent = []
    cp.record_send(e.model("ext1"), p, e.budget())
    sent.append(len(e.guards.records))  # the adapter call would come now: the record already exists
    assert sent == [1]
    record = e.guards.records[0]
    assert (record.task, record.provider, record.model, record.blocked) == ("proc.t", "lunaroute", "ext1", False)
    assert record.level == "internal" and record.replaced == 1 and record.mapping_id == p.mapping_id
    assert len(record.payload_digest) == 64
    dumped = record.model_dump_json() + repr(record)
    assert BIDDER not in dumped and "hello" not in dumped
    cp.record_send(e.model("ext1"), p, e.budget())  # a retried send writes a second record
    assert len(e.guards.records) == 2
    assert e.guards.events[-1] == "record"


def test_record_findings_are_kinds_only(env):
    e = env(SpyGuards())
    request = gen("hello")
    cp, p = prepared(e, request)
    cp.record_send(e.model("ext1"), p, e.budget())
    assert e.guards.records[0].findings == [] and e.guards.records[0].mapping_id is None


@pytest.mark.parametrize("switch", ["fail_record", "fail_digest"])
def test_record_failure_raises_so_nothing_is_sent(env, switch):
    e = env()
    cp, p = prepared(e, gen("hello"))
    setattr(e.guards, switch, True)
    with pytest.raises(ProviderError) as info:
        cp.record_send(e.model("ext1"), p, e.budget())
    assert info.value.kind == "guard_unavailable" and not e.guards.records
    e.guards.fail_with = GuardsRefused
    e.runner._open_until = 0.0  # reset the breaker the first failure opened
    with pytest.raises(ProviderError) as refused:
        cp.record_send(e.model("ext1"), p, e.budget())
    assert refused.value.kind == "guard_refused"


def test_record_hang_is_bounded(env):
    e = env(timeout_s=0.3)
    cp, p = prepared(e, gen("hello"))
    e.guards.hang_record_s = 5.0
    started = time.monotonic()
    with pytest.raises(ProviderError) as info:
        cp.record_send(e.model("ext1"), p, e.budget(attempt_s=2.0))
    assert time.monotonic() - started < 0.6 and info.value.kind == "guard_unavailable"
    assert e.runner.breaker_open()


# -- restore -------------------------------------------------------------------------------------


def test_restore_uses_the_attempts_own_issues(env):
    e = env(SpyGuards())
    request_a = gen(f"offer {BIDDER}", known=KnownValues(bidders=[BIDDER], scope="a"))
    request_b = gen(f"offer {BIDDER}", known=KnownValues(bidders=[BIDDER], scope="b"))
    cp_a, p_a = prepared(e, request_a, pseudonymise=True)
    cp_b, p_b = prepared(e, request_b, pseudonymise=True)
    assert p_a.issued[0].issue_id != p_b.issued[0].issue_id
    assert cp_b.restore(p_b, "winner [BIDDER_A]", e.budget()) == f"winner {BIDDER}"
    assert cp_a.restore(p_a, "winner [BIDDER_A]", e.budget()) == f"winner {BIDDER}"
    assert [i for _, i in e.guards.restored] == [p_b.issued[0].issue_id, p_a.issued[0].issue_id]


def test_restore_does_nothing_for_a_text_that_was_not_pseudonymised(env):
    e = env(SpyGuards())
    cp, p = prepared(e, gen("hello"))
    assert p.issued == ()
    assert cp.restore(p, "reply", e.budget()) == "reply"
    assert e.guards.calls["restore"] == 0


@pytest.mark.parametrize("error", [GuardsUnavailable, GuardsRefused])
def test_restore_failure_is_guard_unavailable(env, error):
    e = env()
    request = gen(f"offer {BIDDER}", known=KnownValues(bidders=[BIDDER]))
    cp, p = prepared(e, request, pseudonymise=True)
    e.guards.fail_restore = True
    e.guards.fail_with = error
    with pytest.raises(ProviderError) as info:
        cp.restore(p, "reply [BIDDER_A]", e.budget())
    assert info.value.kind == "guard_unavailable"
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_pseudonymise_failure_is_an_error_kind_not_a_leak(env):
    e = env()
    e.guards.fail_pseudonymise = True
    request = gen(f"offer {BIDDER}", known=KnownValues(bidders=[BIDDER]))
    cp = e.cp(request, pseudonymise=True)
    build = builder(request, "generate")
    assert cp.preflight([e.model("ext1")], build).failed_kind is None
    with pytest.raises(ProviderError) as info:
        cp.prepare(e.model("ext1"), e.budget(), build)
    assert info.value.kind == "guard_unavailable"


# -- the runner ----------------------------------------------------------------------------------


def test_runner_limit_is_half_the_remaining_call_time():
    now = [100.0]
    runner = GuardRunner(1, timeout_s=2.0, breaker_s=30.0, clock=lambda: now[0])
    try:
        assert runner.limit(101.0) == pytest.approx(0.5)  # half of 1.0 s
        assert runner.limit(110.0) == pytest.approx(2.0)  # the guards timeout caps it
        assert runner.limit(101.0, 100.3) == pytest.approx(0.3)  # the attempt's time left caps it
        assert runner.limit(101.0, 105.0) == pytest.approx(0.5)
        assert runner.limit(100.0) == 0.0
        assert runner.limit(99.0) < 0
        ran = []
        for call_deadline, attempt_deadline in ((100.0, None), (99.0, None), (110.0, 100.0), (110.0, 99.0)):
            with pytest.raises(ProviderError) as info:
                runner.run(lambda: ran.append(1), call_deadline=call_deadline, attempt_deadline=attempt_deadline)
            assert info.value.kind == "guard_unavailable"
        assert ran == [] and not runner.breaker_open()  # nothing ran; a short limit does not open the breaker
        assert runner.run(lambda: 7, call_deadline=101.0) == 7
    finally:
        runner.close()


def test_runner_rejects_zero_workers():
    with pytest.raises(ValueError):
        GuardRunner(0, 1.0, 1.0)
    GuardRunner(1, 1.0, 1.0).close()


def test_runner_timeout_returns_within_limit_and_opens_breaker():
    runner = GuardRunner(1, timeout_s=0.2, breaker_s=30.0)
    release = threading.Event()
    try:
        started = time.monotonic()
        with pytest.raises(ProviderError) as info:
            runner.run(lambda: release.wait(5), call_deadline=time.monotonic() + 60)
        assert 0.15 <= time.monotonic() - started < 0.6
        assert info.value.kind == "guard_unavailable"
        assert runner.breaker_open() and runner.stats()["timeouts"] == 1
    finally:
        release.set()
        runner.close()


def test_runner_busy_fails_fast():
    runner = GuardRunner(1, timeout_s=5.0, breaker_s=30.0)
    started, release = threading.Event(), threading.Event()
    threading.Thread(target=lambda: runner.run(lambda: (started.set(), release.wait(5)),
                                               call_deadline=time.monotonic() + 60), daemon=True).start()
    try:
        assert started.wait(2)
        t0 = time.monotonic()
        with pytest.raises(ProviderError) as info:
            runner.run(lambda: 1, call_deadline=time.monotonic() + 60)
        assert time.monotonic() - t0 < 0.1 and info.value.kind == "guard_unavailable"
        assert runner.stats()["busy"] == 1 and not runner.breaker_open()
    finally:
        release.set()
        runner.close()


def test_abandoned_work_cannot_leak_threads_without_bound():
    runner = GuardRunner(2, timeout_s=0.05, breaker_s=0.0)  # breaker off: every call is tried
    release = threading.Event()
    before = threading.active_count()
    try:
        for _ in range(10):
            with pytest.raises(ProviderError):
                runner.run(lambda: release.wait(5), call_deadline=time.monotonic() + 60)
        assert threading.active_count() <= before + 1
        assert runner.stats()["busy"] >= 1  # the two workers were taken: later calls failed at once
    finally:
        release.set()
        runner.close()


def test_breaker_skips_guards_calls():
    now = [0.0]
    runner = GuardRunner(1, timeout_s=1.0, breaker_s=30.0, clock=lambda: now[0])
    calls = []

    def boom():
        raise GuardsUnavailable("down")

    try:
        with pytest.raises(ProviderError):
            runner.run(boom, call_deadline=100.0)
        assert runner.breaker_open()
        for _ in range(3):
            with pytest.raises(ProviderError) as info:
                runner.run(lambda: calls.append(1), call_deadline=100.0)
            assert info.value.kind == "guard_unavailable"
        assert calls == [] and runner.stats()["breaker_rejected"] == 3
        now[0] = 31.0  # the breaker closes after its delay
        assert runner.run(lambda: 5, call_deadline=200.0) == 5
    finally:
        runner.close()


def test_scan_refusal_does_not_open_breaker(env):
    runner = GuardRunner(1, 1.0, 30.0)
    try:
        def refuse():
            raise GuardsRefused("no")
        with pytest.raises(ProviderError) as info:
            runner.run(refuse, call_deadline=time.monotonic() + 60)
        assert info.value.kind == "guard_refused" and not runner.breaker_open()
    finally:
        runner.close()
    e = env()
    cp = e.cp(gen(f"total {AMOUNT}"))
    build = builder(gen(f"total {AMOUNT}"), "generate")
    cp.preflight([e.model("ext1")], build)
    with pytest.raises(ProviderError):
        cp.prepare(e.model("ext1"), e.budget(), build)
    assert not e.scan_runner.breaker_open() and not e.runner.breaker_open()


def test_errors_carry_no_text_or_cause(env):
    marker = "SECRET-MARKER-123 Societe Fictive Omega"
    runner = GuardRunner(1, 1.0, 0.0)
    try:
        for error in (GuardsRefused(marker), GuardsUnavailable(marker), ValueError(marker), KeyError(marker)):
            def fail(error=error):
                raise error
            with pytest.raises(ProviderError) as info:
                runner.run(fail, call_deadline=time.monotonic() + 60)
            exc = info.value
            assert exc.__cause__ is None and exc.__context__ is None
            rendered = str(exc) + repr(exc) + repr(exc.args) + "".join(traceback.format_exception(exc))
            assert "SECRET-MARKER" not in rendered and BIDDER not in rendered
    finally:
        runner.close()


def test_nothing_in_prepared_or_preflight_repr_or_logs(env, caplog):
    caplog.set_level("DEBUG", logger="afi.inference.protection")
    e = env()
    request = gen(f"id {CIN} total {AMOUNT} {BIDDER}", known=KnownValues(bidders=[BIDDER]))
    cp = e.cp(request)
    build = builder(request, "generate")
    pf = cp.preflight([e.model("ext1")], build)
    with pytest.raises(ProviderError):
        cp.prepare(e.model("ext1"), e.budget(), build)
    ok_cp, p = prepared(e, gen("hello"))
    seen = repr(pf) + repr(p) + repr(build(e.model("ext1"), ("hello",))) + caplog.text
    for marker in (CIN, AMOUNT, BIDDER, "hello"):
        assert marker not in seen


def test_env_teardown_leaves_no_guards_threads(tmp_path):
    before = {t for t in threading.enumerate() if t.name.startswith("inference-guards-")}
    e = Env(tmp_path, SpyGuards())
    deadline = e.rt.clock() + 5
    assert e.runner.run(lambda: 1, call_deadline=deadline) == 1
    assert e.scan_runner.run(lambda: 2, call_deadline=deadline) == 2
    e.close()
    mine = [t for t in threading.enumerate() if t.name.startswith("inference-guards-") and t not in before]
    for t in mine:
        t.join(2)
    assert not any(t.is_alive() for t in mine)
