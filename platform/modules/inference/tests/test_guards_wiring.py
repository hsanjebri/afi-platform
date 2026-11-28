"""Leak and wiring tests of the protection layer, through the real adapters, the real HTTP client and
fake servers on 127.0.0.1, with the in-memory guards double (no database, no Redis).

Every leak check reads what the FAKE PROVIDER SERVER ACTUALLY RECEIVED (its recorded request bodies and
headers), never a return value. Fake values only: CIN `00000000`, bidder `Societe Fictive Omega`, amount
`9999 DT`, person `M. Fakename Alpha`.
"""
import json
import logging
import re
import socket
import ssl
import threading
import time
import traceback

import pytest

from modules.guards.contract import GuardsRefused, GuardsUnavailable, redact_personal_data
from modules.inference.adapters.base import ProviderError
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.adapters.openai_compat import OpenAICompatAdapter
from modules.inference.cache import MemoryCache
from modules.inference.contract import (
    DecideRequest,
    EmbedRequest,
    GenerateRequest,
    KnownValues,
    NoModelAvailable,
    OperationMismatch,
    PolicyBlocked,
    decide,
    embed,
    generate,
    stream,
)
from modules.inference.locality import addresses_are_local
from modules.inference.protection import GuardRunner
from modules.inference import service
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.tests.fake_http_server import FakeHTTPServer, Respond
from modules.inference.tests.guards_double import MemoryGuards, SpyGuards
from modules.inference.tests.helpers import http_model, write_registry
from modules.inference.tests.netaudit import NetworkAudit
from modules.inference.tests.openai_fixtures import (
    BUDGETS,
    build_runtime,
    openai_handler,
    resolver_to,
    standard_models,
    standard_tasks,
)
from modules.inference.tests.tls_certs import make_cert

BOUND = BUDGETS["call_s"] + 1.0
OK = openai_handler({"*": "ok"})

CIN_FORMS = {"cin-ascii": "00000000", "cin-arabic": "٠" * 8, "cin-spaced": "0000 0000", "cin-hyphen": "0000-0000"}
AMOUNT_FORMS = {"amount": "9999 DT", "amount-arabic": "٩٩٩٩ DT"}
BIDDER = "Societe Fictive Omega"
PERSON = "M. Fakename Alpha"
AMOUNT = AMOUNT_FORMS["amount"]
CIN = CIN_FORMS["cin-ascii"]
# every written form planted anywhere in this file, plus the digit runs and the case-folded names
MARKERS = [*CIN_FORMS.values(), *AMOUNT_FORMS.values(), "0000", "9999", "٩٩٩٩", BIDDER, PERSON,
           "Fictive", "Fakename"]
_ARABIC_DIGITS = {0x0660 + i: ord("0") + i for i in range(10)}


# -- scaffolding ------------------------------------------------------------------------------------


def write_wiring_registry(tmp_path):
    models = [*standard_models(), http_model("lunaroute.verb", name="luna-verb", decide_mode="verbalized")]

    def task(name, operation, model, fallbacks=(), priority="live", pseudonymise=False):
        return {"task": name, "operation": operation, "priority": priority, "model": model,
                "fallbacks": list(fallbacks), "pseudonymise": pseudonymise}

    tasks = [*standard_tasks(),
             task("proc.pick_verb_luna", "decide", "lunaroute.verb"),
             task("proc.pick_ollama", "decide", "ollama.chat"),
             task("proc.emb_ollama", "embed", "ollama.embed", priority="background"),
             task("proc.gen2", "generate", "lunaroute.chat", ["lunaroute.chat2", "ollama.chat"]),
             task("proc.gen2_only", "generate", "lunaroute.chat", ["lunaroute.chat2"]),
             task("proc.pseudo_gen", "generate", "lunaroute.chat", pseudonymise=True),
             task("proc.pseudo_gen_fb", "generate", "lunaroute.chat", ["ollama.chat"], pseudonymise=True),
             task("proc.pseudo_pick", "decide", "lunaroute.chat", pseudonymise=True),
             task("proc.pseudo_pick_verb", "decide", "lunaroute.verb", pseudonymise=True),
             task("proc.pseudo_emb", "embed", "lunaroute.embed", priority="background", pseudonymise=True),
             task("proc.pseudo_stream", "stream", "lunaroute.chat", pseudonymise=True)]
    directory = tmp_path / "wiring-registry"
    directory.mkdir(exist_ok=True)
    return write_registry(directory, models, tasks)


class RecordingCache:
    """Not a NullCache, so the service uses it when it gets that far; backed by memory; records every call."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._inner = MemoryCache()

    def get(self, key, *, limit_s):
        self.calls.append("get")
        return self._inner.get(key)

    def set(self, key, value, ttl_s, *, limit_s):
        self.calls.append("set")
        self._inner.set(key, value, ttl_s)


class World:
    """Servers and runtimes of one test, all shut down at the end (hanging guards calls released first)."""

    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.registry = write_wiring_registry(tmp_path)
        self.servers: list[FakeHTTPServer] = []
        self.runtimes = []
        self.releases: list[threading.Event] = []

    def server(self, handler=OK, **kwargs) -> FakeHTTPServer:
        server = FakeHTTPServer(handler, **kwargs)
        self.servers.append(server)
        return server

    def runtime(self, servers, *, guards=None, **kwargs):
        guards = guards if guards is not None else MemoryGuards()
        self.releases.append(guards.release)
        rt = build_runtime(self.registry, servers, guards=guards, **kwargs)
        self.runtimes.append(rt)
        return rt

    def set_runner(self, rt, *, workers=4, timeout_s=2.0, breaker_s=30.0, lane: str = "both") -> None:
        """Replace the runner of a lane ("store", "scan" or "both"), closing the one it replaces."""
        assert lane in ("store", "scan", "both")
        if lane in ("store", "both"):
            rt.guard_runner.close()
            rt.guard_runner = GuardRunner(workers, timeout_s, breaker_s, rt.clock)
        if lane in ("scan", "both"):
            rt.scan_runner.close()
            rt.scan_runner = GuardRunner(workers, timeout_s, breaker_s, rt.clock)

    def block_worker(self, rt, lane: str = "scan") -> None:
        """Occupy the only worker of a lane's runner with a job that waits, so that the next call finds none free."""
        runner = rt.scan_runner if lane == "scan" else rt.guard_runner
        gate = threading.Event()
        self.releases.append(gate)

        def hold():
            try:
                runner.run(gate.wait, call_deadline=rt.clock() + 100)
            except ProviderError:
                pass

        threading.Thread(target=hold, daemon=True).start()
        deadline = time.monotonic() + 3.0
        while runner.stats()["idle"] != 0:
            assert time.monotonic() < deadline, "the blocking job never reached the worker"
            time.sleep(0.005)

    def rows(self, rt):
        rt.meter.flush(5.0)
        return rt.meter._sink.rows

    def close(self) -> None:
        for event in self.releases:
            event.set()
        for rt in self.runtimes:
            shutdown(rt)
        for server in self.servers:
            server.stop()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def connects(audit: NetworkAudit):
    return [e for e in audit.events if e.event in ("socket.connect", "socket.connect_ex")]


def msg(role: str, content: str, level: str | None = "internal") -> dict:
    return {"role": role, "content": content, "level": level}


def gen(task="proc.gen", text="question publique", level="public", **kw) -> GenerateRequest:
    return GenerateRequest(task=task, messages=[msg("user", text, level)], **kw)


def pick(task="proc.pick", messages=None, options=("alpha-option", "beta-option"), level="public", **kw):
    return DecideRequest(task=task, messages=messages or [msg("user", "question publique", level)],
                         options=list(options), options_level=level, **kw)


def embedding(task="proc.emb", texts=("un texte",), level="public", **kw) -> EmbedRequest:
    return EmbedRequest(task=task, texts=list(texts), level=level, **kw)


def wire_strings(request) -> list[str]:
    body = request.json
    if "messages" in body:
        return [m["content"] for m in body["messages"]]
    return list(body["input"])


def haystack(server) -> list[str]:
    """Every form of everything one server received: raw body, parsed and re-serialised body, headers, path."""
    out: list[str] = []
    for r in list(server.requests):
        # the client's own Host (this server's address, its port chosen by the system) and an honest
        # Content-Length are not content; any other value of those two headers is searched like the rest
        headers = {name: value for name, value in r.headers.items()
                   if not (name == "host" and value == f"{server.host}:{server.port}")
                   and not (name == "content-length" and value == str(len(r.body)))}
        out += [r.body.decode("utf-8", "replace"), json.dumps(r.json, ensure_ascii=False),
                json.dumps(headers, ensure_ascii=False), r.path]
    return out


def leaks(servers, markers=MARKERS) -> list[str]:
    """The markers found in anything the servers received, in any case, and, in the strings of the
    messages themselves, as a digit run once separators and Arabic-Indic digits are stripped."""
    hits: list[str] = []
    for server in servers:
        for text in haystack(server):
            low = text.casefold()
            hits += [m for m in markers if m in text or m.casefold() in low]
        for r in list(server.requests):
            for s in wire_strings(r):
                digits = re.sub(r"\D", "", s.translate(_ARABIC_DIGITS))
                hits += [d for d in ("00000000", "9999") if d in digits]
    return hits


def sent_strings(server) -> list[str]:
    return [s for r in list(server.requests) for s in wire_strings(r)]


def run(request):
    if isinstance(request, EmbedRequest):
        return embed(request)
    if isinstance(request, DecideRequest):
        return decide(request)
    return generate(request)


def f1_rows(rows):
    return [r for r in rows if r.attempt == 0 and r.outcome == "failed"]


# -- S2: no marker reaches a non-local provider --------------------------------------------------------

KNOWN_FOR = {"bidder": KnownValues(bidders=[BIDDER]), "person": KnownValues(persons=[PERSON])}
TEXT_FOR = {**CIN_FORMS, **AMOUNT_FORMS, "bidder": BIDDER, "person": PERSON}
# shape -> (task of a plain lunaroute-only chain, task of the pseudonymising chain or None)
SCENARIOS = {
    "generate-user": ("proc.only_luna", "proc.pseudo_gen"),
    "generate-system": ("proc.only_luna", "proc.pseudo_gen"),
    "stream-user": ("proc.stream_luna", None),
    "decide-logprobs-message": ("proc.pick_luna", "proc.pseudo_pick"),
    "decide-logprobs-option": ("proc.pick_luna", "proc.pseudo_pick"),
    "decide-verbalized-message": ("proc.pick_verb_luna", "proc.pseudo_pick_verb"),
    "decide-verbalized-option": ("proc.pick_verb_luna", "proc.pseudo_pick_verb"),
    "embed-first": ("proc.emb_luna", "proc.pseudo_emb"),
    "embed-second": ("proc.emb_luna", "proc.pseudo_emb"),
}


def build_request(shape: str, task: str, text: str, known):
    if shape.startswith(("generate", "stream")):
        if shape.endswith("system"):
            messages = [msg("system", f"Contexte: {text}"), msg("user", "Question neutre.")]
        else:
            messages = [msg("system", "Instruction fixe."), msg("user", f"Voici: {text}")]
        return GenerateRequest(task=task, messages=messages, known=known)
    if shape.startswith("decide"):
        if shape.endswith("option"):
            messages, options = [msg("user", "Quel choix?")], [f"Choisir {text}", "beta-option"]
        else:
            messages, options = [msg("user", f"Cas: {text}")], ["alpha-option", "beta-option"]
        return DecideRequest(task=task, messages=messages, options=options, options_level="internal", known=known)
    texts = [f"texte {text}", "autre texte"] if shape == "embed-first" else ["premier texte", f"texte {text}"]
    return EmbedRequest(task=task, texts=texts, level="internal", known=known)


def call(shape: str, request):
    if shape.startswith("stream"):
        return list(stream(request))
    return run(request)


MATRIX = [pytest.param(shape, pseudo, kind, id=f"{'pseudo-' if pseudo else ''}{shape}-{kind}")
          for shape, (_plain, pseudo_task) in SCENARIOS.items()
          for pseudo in (False, True) if (not pseudo or pseudo_task)
          for kind in TEXT_FOR]


@pytest.mark.parametrize("shape,pseudo,kind", MATRIX)
def test_markers_never_reach_the_provider(world, shape, pseudo, kind):
    luna = world.server()
    guards = MemoryGuards(amounts=tuple(AMOUNT_FORMS.values()))
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    task = SCENARIOS[shape][1 if pseudo else 0]
    request = build_request(shape, task, TEXT_FOR[kind], KNOWN_FOR.get(kind))
    # personal data (and a known person) is redacted and the call leaves; a dinar amount or a known bidder
    # is confidential and has no pseudonymising task: refused with nothing sent
    leaves = pseudo or kind.startswith("cin") or kind == "person"
    with use_runtime(rt):
        if leaves:
            call(shape, request)
        else:
            with pytest.raises(PolicyBlocked):
                call(shape, request)
    assert leaks([luna]) == []
    assert luna.request_count() == (1 if leaves else 0)
    if leaves:
        sent = " ".join(sent_strings(luna))
        placeholders = {"cin": ("[CIN]",), "person": ("[NAME]", "[PERSON_"), "amount": ("[AMOUNT_",),
                        "bidder": ("[BIDDER_",)}[kind.split("-")[0]]
        assert any(p in sent for p in placeholders if pseudo or p != "[AMOUNT_" and p != "[BIDDER_")


def test_pseudonymising_task_sends_placeholders_and_restores_the_reply(world):
    reply = openai_handler({"*": "reply:Le gagnant est [BIDDER_A]."})

    def handler(request):  # a decision and an embedding are answered normally, a plain generate with the reply
        last = request.json.get("messages", [{}])[-1].get("content", "")
        return OK(request) if "input" in request.json or "Choose exactly" in last else reply(request)

    luna = world.server(handler)
    guards = SpyGuards(amounts=(AMOUNT,))
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    request = GenerateRequest(task="proc.pseudo_gen", messages=[msg("user", f"Offre de {BIDDER} pour {AMOUNT}.")],
                              known=KnownValues(bidders=[BIDDER]))
    with use_runtime(rt):
        result = generate(request)
    assert result.text == f"Le gagnant est {BIDDER}."  # restored for the caller only
    assert leaks([luna]) == []
    sent = sent_strings(luna)
    assert "Offre de [BIDDER_A] pour [AMOUNT_A]." in sent
    assert len(guards.records) == 1 and guards.records[0].replaced >= 2
    assert guards.records[0].mapping_id is not None
    # decide and embed on the same kind of task: placeholders out, the choice mapped back by code
    with use_runtime(rt):
        decision = decide(DecideRequest(task="proc.pseudo_pick", messages=[msg("user", f"Offre de {BIDDER}.")],
                                        options=[f"Retenir {BIDDER}", "Rejeter"], options_level="internal",
                                        known=KnownValues(bidders=[BIDDER])))
        embed(EmbedRequest(task="proc.pseudo_emb", texts=[f"{BIDDER} {AMOUNT}"], level="internal",
                           known=KnownValues(bidders=[BIDDER])))
    assert decision.choice in (f"Retenir {BIDDER}", "Rejeter")
    assert leaks([luna]) == []
    assert guards.calls["restore"] == 1  # only the generate reply is restored


def test_pseudonymising_task_refuses_stream_before_io(world):
    luna, olla = world.server(), world.server()
    guards = MemoryGuards()
    cache = RecordingCache()
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards, cache=cache)
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(OperationMismatch):
            stream(gen("proc.pseudo_stream"))
    assert connects(audit) == [] and luna.request_count() == 0 and olla.request_count() == 0
    assert sum(guards.calls.values()) == 0
    assert cache.calls == []


# -- S3: values split across strings --------------------------------------------------------------------

SPLITS = {"digits": ["0000", "0000"], "amount": ["9999", "DT"], "bidder": ["Societe Fictive", "Omega"]}


def _split_request(shape: str, task: str, parts, kind: str):
    known = KnownValues(bidders=[BIDDER]) if kind == "bidder" else None
    if shape == "embed":
        return EmbedRequest(task=task, texts=list(parts), level="internal", known=known)
    return DecideRequest(task=task, messages=[msg("user", p) for p in parts], options=["alpha-option", "beta-option"],
                         options_level="internal", known=known)


@pytest.mark.parametrize("shape", ["embed", "decide"])
def test_split_values_never_reach_the_provider(world, shape):
    only, with_local = ("proc.emb_luna", "proc.emb") if shape == "embed" else ("proc.pick_luna", "proc.pick")
    for kind, parts in SPLITS.items():
        luna, olla = world.server(), world.server()
        rt = world.runtime({"lunaroute": luna, "ollama": olla})
        with use_runtime(rt):
            with pytest.raises(PolicyBlocked):
                run(_split_request(shape, only, parts, kind))
        assert luna.request_count() == 0 and leaks([luna]) == [], kind
        # with a local fallback the local model serves, with the original strings, and lunaroute stays untouched
        with use_runtime(rt):
            result = run(_split_request(shape, with_local, parts, kind))
        assert result.usage.model.startswith("ollama.") and result.usage.fallback_used, kind
        assert luna.request_count() == 0 and olla.request_count() == 1, kind
        assert parts[0] in " ".join(sent_strings(olla)) and parts[1] in " ".join(sent_strings(olla)), kind
    # control: the same shapes with harmless parts are served by lunaroute
    luna = world.server()
    rt = world.runtime({"lunaroute": luna})
    with use_runtime(rt):
        run(_split_request(shape, only, ["alpha", "beta"], "none"))
    assert luna.request_count() == 1


SPLIT_OPTIONS = {"digits": ["0000", "0000x"], "amount": ["9999", "DT"], "bidder": ["Societe Fictive", "Omega"]}
DECIDE_TASKS = {"logprobs": "proc.pick_luna", "verbalized": "proc.pick_verb_luna"}


@pytest.mark.parametrize("mode", list(DECIDE_TASKS))
def test_value_split_across_options_never_reaches_the_provider(world, mode):
    task = DECIDE_TASKS[mode]
    for kind, options in SPLIT_OPTIONS.items():
        luna = world.server()
        rt = world.runtime({"lunaroute": luna})
        known = KnownValues(bidders=[BIDDER]) if kind == "bidder" else None
        with use_runtime(rt):
            with pytest.raises(PolicyBlocked):
                decide(DecideRequest(task=task, messages=[msg("user", "Quel choix?")], options=options,
                                     options_level="internal", known=known))
        assert luna.requests == [] and haystack(luna) == [], (mode, kind)
        assert leaks([luna]) == [], (mode, kind)


@pytest.mark.parametrize("mode", list(DECIDE_TASKS))
@pytest.mark.parametrize("options", [["oui", "non"], ["1", "2", "3"], ["10", "20"], ["Oui", "Non"],
                                     ["alpha-option", "beta-option"]], ids=lambda o: "-".join(o))
def test_ordinary_short_options_are_served(world, mode, options):
    luna = world.server()
    rt = world.runtime({"lunaroute": luna})
    with use_runtime(rt):
        result = decide(DecideRequest(task=DECIDE_TASKS[mode], messages=[msg("user", "Quel choix?")],
                                      options=options, options_level="internal"))
    assert result.choice in options and luna.request_count() == 1


SPANNING = {
    "decide-logprobs": "proc.pick_luna",
    "decide-verbalized": "proc.pick_verb_luna",
    "generate-system": "proc.only_luna",
}


@pytest.mark.parametrize("name", list(SPANNING))
def test_value_spanning_sent_messages_never_reaches_the_provider(world, name):
    luna = world.server()
    rt = world.runtime({"lunaroute": luna})
    known = KnownValues(bidders=["Societe Fictive Choose"])
    if name.startswith("decide"):  # the message ends the name, the generated instruction starts with `Choose`
        def request(k):
            return DecideRequest(task=SPANNING[name], messages=[msg("user", "Le dossier de Societe Fictive")],
                                 options=["alpha-option", "beta-option"], options_level="internal", known=k)
    else:  # the system message ends the name, the user message starts with `Choose`
        def request(k):
            return GenerateRequest(task=SPANNING[name], known=k, messages=[
                msg("system", "Le dossier de Societe Fictive"), msg("user", "Choose une reponse courte.")])
    with use_runtime(rt):
        with pytest.raises(PolicyBlocked):
            run(request(known))
    assert luna.request_count() == 0
    # control: without the known name the very same messages are served
    with use_runtime(rt):
        run(request(None))
    assert luna.request_count() == 1


# -- S1: the scan is on what is sent -------------------------------------------------------------------


class RecordingAdapter:
    """Registered as provider `lunaroute`: records the very objects it is handed, then delegates."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.received: list[list] = []

    def chat(self, call, budget):
        self.received.append(list(call.messages))
        return self._inner.chat(call, budget)

    def chat_stream(self, call, budget, *, stream_deadline):
        self.received.append(list(call.messages))
        return self._inner.chat_stream(call, budget, stream_deadline=stream_deadline)

    def embed(self, call, budget):
        self.received.append(list(call.texts))
        return self._inner.embed(call, budget)

    def close(self):
        self._inner.close()


def _by_operation(world, task_for):
    luna = world.server()
    guards = SpyGuards()
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    adapter = RecordingAdapter(rt.adapters["lunaroute"])
    rt.adapters["lunaroute"] = adapter
    return luna, guards, rt, adapter


OPERATIONS = {
    "generate": lambda t: generate(GenerateRequest(task="proc.only_luna", messages=[msg("system", "Regle fixe."),
                                                   msg("user", f"Dossier {t}")])),
    "decide": lambda t: decide(DecideRequest(task="proc.pick_luna", messages=[msg("user", f"Dossier {t}")],
                                             options=[f"Retenir {t}", "Rejeter"], options_level="internal")),
    "embed": lambda t: embed(EmbedRequest(task="proc.emb_luna", texts=[f"Dossier {t}", "autre texte"],
                                          level="internal")),
    "stream": lambda t: list(stream(GenerateRequest(task="proc.stream_luna", messages=[msg("user", f"Dossier {t}")]))),
}


def test_adapter_receives_the_scanned_string_objects(world):
    for name, operation in OPERATIONS.items():
        luna, guards, rt, adapter = _by_operation(world, None)
        with use_runtime(rt):
            operation(f"client {CIN}")  # a redaction happens, so the sent strings are new objects
        assert len(adapter.received) == 1, name
        scanned_ids = {id(s) for s in guards.scanned}
        for item in adapter.received[0]:
            content = item if isinstance(item, str) else item.content
            assert id(content) in scanned_ids, f"{name}: a string handed to the adapter was not scanned as such"
            assert CIN not in content


def test_sent_strings_are_exactly_the_scanned_strings(world):
    for name, operation in OPERATIONS.items():
        luna, guards, rt, _adapter = _by_operation(world, None)
        with use_runtime(rt):
            operation(f"client {CIN}")
        received = sent_strings(luna)
        assert received and leaks([luna]) == [], name
        scanned = set(guards.scanned)
        for s in received:
            assert s in scanned, f"{name}: a string that arrived at the provider was never scanned"
        assert " ".join(received) in scanned and "".join(received) in scanned, name
        assert any("[CIN]" in s for s in received), name


@pytest.mark.parametrize("mode", ["logprobs", "verbalized"])
def test_decision_with_26_capitalised_options_is_not_refused_as_personal(world, mode):
    task = "proc.pick_luna" if mode == "logprobs" else "proc.pick_verb_luna"
    counts = (26, 20) if mode == "logprobs" else (26,)  # over 20 options even a logprobs model answers verbalised
    for count in counts:
        luna = world.server()
        guards = SpyGuards()
        rt = world.runtime({"lunaroute": luna}, guards=guards)
        options = [f"Option{chr(65 + i)}" for i in range(count)]
        with use_runtime(rt):
            result = decide(DecideRequest(task=task, messages=[msg("user", "Quel dossier?")], options=options,
                                          options_level="internal"))
        assert result.choice in options and result.usage.model.startswith("lunaroute."), count
        assert luna.request_count() == 1 and len(guards.records) == 1, count
        assert result.method == ("logprobs" if (mode == "logprobs" and count == 20) else "verbalized")


# -- S4: failure codes ---------------------------------------------------------------------------------


def test_request_over_the_size_limit_is_f1_even_if_redaction_shrinks_it(world):
    source = (CIN + " ") * 9000 + "x" * 9000  # 90,000 characters, 9,000 identifiers
    texts = [source, source, source]
    assert all(len(t) < 200_000 for t in texts) and sum(len(t) for t in texts) == 270_000
    shrunk = sum(len(redact_personal_data(t, []).text) for t in texts)
    assert shrunk < 200_000  # redaction alone would have brought the request under the limit
    luna, olla = world.server(), world.server()
    guards, cache = SpyGuards(), RecordingCache()
    # scanning 270,000 characters takes real time on a loaded machine: this test is about the size rule, so
    # the guards wait and the call time are generous enough for the scan to finish and report its code
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards, cache=cache, guards_timeout_s=20.0,
                       budgets={"call_s": 60.0, "attempt_s": 30.0, "read_s": 5.0})
    request = GenerateRequest(task="proc.gen", messages=[msg("user", t) for t in texts])
    with use_runtime(rt):
        result = generate(request)
    assert result.usage.model == "ollama.chat" and olla.request_count() == 1
    assert luna.request_count() == 0 and guards.records == []
    assert cache.calls == []
    f1 = f1_rows(world.rows(rt))
    assert len(f1) == 1 and f1[0].error_kind == "guard_refused" and f1[0].provider is None and f1[0].model is None


def test_scanner_error_on_screen_is_f1_even_if_the_next_scan_allows(world):
    luna, olla = world.server(), world.server()
    guards, cache = MemoryGuards(), RecordingCache()
    guards.scan_failure_codes = [["scanner_error"]]
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards, cache=cache)
    with use_runtime(rt):
        result = generate(gen("proc.gen"))
    assert result.usage.model == "ollama.chat" and luna.request_count() == 0 and olla.request_count() == 1
    assert guards.calls["record"] == 0 and cache.calls == []
    f1 = f1_rows(world.rows(rt))
    assert len(f1) == 1 and f1[0].error_kind == "guard_refused"
    # no local fallback: the call is refused as unavailable, with nothing sent and nothing cached
    luna = world.server()
    guards, cache = MemoryGuards(), RecordingCache()
    guards.scan_failure_codes = [["scanner_error"]]
    rt = world.runtime({"lunaroute": luna}, guards=guards, cache=cache)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(gen("proc.only_luna"))
    assert luna.request_count() == 0 and cache.calls == []
    assert len(f1_rows(world.rows(rt))) == 1


class FailsOnNthScan(SpyGuards):
    """The scans before the n-th are the real ones; the n-th returns a failure code."""

    def __init__(self, nth: int, code: str) -> None:
        super().__init__()
        self.nth, self.code = nth, code

    def scan(self, request):
        if len(self.scanned) == self.nth:
            self.scan_failure_codes = [[self.code]]
        return super().scan(request)


def test_failure_code_in_chain_skips_later_external_models(world):
    luna, olla = world.server(), world.server()
    cache = RecordingCache()
    guards = FailsOnNthScan(1, "input_too_complex")  # one screen scan for one message, then the first model's scan
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards, cache=cache)
    with use_runtime(rt):
        result = generate(gen("proc.gen2"))
    assert result.usage.model == "ollama.chat" and olla.request_count() == 1
    assert luna.request_count() == 0  # neither lunaroute.chat nor lunaroute.chat2
    assert guards.calls["record"] == 0
    failed = [r for r in world.rows(rt) if r.outcome == "failed"]
    assert [r.error_kind for r in failed] == ["guard_refused"]  # the one F1 row; no guard_skipped row
    assert "set" not in cache.calls  # a failure code inside the chain forbids the cache write
    assert not any(r.error_kind == "guard_skipped" for r in world.rows(rt))


# -- T2 and the time bounds ------------------------------------------------------------------------------


def test_preflight_timeout_leaves_half_the_call_for_local_fallback(world):
    luna, olla = world.server(), world.server()
    guards = MemoryGuards()
    guards.hang_redact_s = 5
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards)  # default guards timeout, 2 s
    started = time.monotonic()
    with use_runtime(rt):
        result = generate(gen("proc.gen"))
    assert time.monotonic() - started < BOUND
    assert result.usage.model == "ollama.chat" and olla.request_count() == 1 and luna.request_count() == 0


def test_slow_guards_are_bounded_by_the_call_deadline(world):
    for switch in ("hang_redact_s", "hang_scan_s", "hang_record_s"):
        luna = world.server()
        guards = MemoryGuards()
        setattr(guards, switch, 5)
        rt = world.runtime({"lunaroute": luna}, guards=guards)
        started = time.monotonic()
        with use_runtime(rt), pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna"))
        assert time.monotonic() - started < BOUND, switch
        assert luna.request_count() == 0, switch
    # pseudonymise hangs before anything is sent; restore hangs after the send: the local model then serves
    luna = world.server()
    guards = MemoryGuards()
    guards.hang_pseudonymise_s = 5
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    started = time.monotonic()
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(GenerateRequest(task="proc.pseudo_gen", messages=[msg("user", f"Offre de {BIDDER}")],
                                 known=KnownValues(bidders=[BIDDER])))
    assert time.monotonic() - started < BOUND and luna.request_count() == 0
    luna, olla = world.server(), world.server()
    guards = MemoryGuards()
    guards.hang_restore_s = 5
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards)
    started = time.monotonic()
    with use_runtime(rt):
        result = generate(GenerateRequest(task="proc.pseudo_gen_fb", messages=[msg("user", f"Offre de {BIDDER}")],
                                          known=KnownValues(bidders=[BIDDER])))
    assert time.monotonic() - started < BOUND
    assert result.usage.model == "ollama.chat" and leaks([luna]) == []


# -- E1, E2: one record per send, before it; none when it cannot be written ------------------------------


def _spying(inner, guards, seen):
    def handle(request):
        seen.append(len(guards.records))  # records already written when the request arrives
        guards.events.append("request")
        return inner(request)

    return handle


def _decide(task, text, level="internal"):
    return pick(task, messages=[msg("user", text, level)], level=level)


# operation -> (task, model id recorded, request factory, call); every one sends once to lunaroute
OPERATIONS_SENT = {
    "generate": ("proc.only_luna", "lunaroute.chat",
                 lambda text: gen("proc.only_luna", text=text, level="internal"), run),
    "decide-logprobs": ("proc.pick_luna", "lunaroute.chat",
                        lambda text: _decide("proc.pick_luna", text), run),
    "decide-verbalized": ("proc.pick_verb_luna", "lunaroute.verb",
                          lambda text: _decide("proc.pick_verb_luna", text), run),
    "embed": ("proc.emb_luna", "lunaroute.embed",
              lambda text: embedding("proc.emb_luna", texts=[text], level="internal"), run),
    "stream": ("proc.stream_luna", "lunaroute.chat",
               lambda text: gen("proc.stream_luna", text=text, level="internal"), lambda r: list(stream(r))),
}


@pytest.mark.parametrize("text", ["texte propre", f"client {CIN}"], ids=["clean", "redacted"])
@pytest.mark.parametrize("name", list(OPERATIONS_SENT))
def test_one_record_per_send(world, name, text):
    _task, model, make, invoke = OPERATIONS_SENT[name]
    seen: list[int] = []
    guards = SpyGuards()
    luna = world.server(_spying(OK, guards, seen))
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    with use_runtime(rt):
        invoke(make(text))
    assert luna.request_count() == 1 and len(guards.records) == 1
    assert seen == [1]  # the record was complete before the request reached the server
    assert guards.events.index("record") < guards.events.index("request")
    record = guards.records[0]
    assert record.provider == "lunaroute" and record.model == model and record.level == "internal"
    assert record.replaced == (1 if CIN in text else 0) and record.blocked is False
    assert re.fullmatch(r"[0-9a-f]{64}", record.payload_digest)
    dumped = record.model_dump_json()
    assert not any(m.casefold() in dumped.casefold() for m in MARKERS) and "texte propre" not in dumped
    assert leaks([luna]) == []


@pytest.mark.parametrize("name", list(OPERATIONS_SENT))
def test_retry_writes_one_record_per_send(world, name):
    _task, _model, make, invoke = OPERATIONS_SENT[name]
    seen: list[int] = []
    guards = SpyGuards()
    attempts: list[int] = []

    def flaky(request):
        attempts.append(1)
        return Respond(status=503) if len(attempts) == 1 else OK(request)

    luna = world.server(_spying(flaky, guards, seen))
    rt = world.runtime({"lunaroute": luna}, guards=guards, budgets={"max_attempts": 2})
    with use_runtime(rt):
        invoke(make(f"client {CIN}"))
    assert luna.request_count() == 2 and len(guards.records) == 2
    assert seen == [1, 2]  # one record per send, each written before its request
    assert guards.events[-4:] == ["record", "request", "record", "request"]
    assert leaks([luna]) == []
    assert all(r.replaced == 1 for r in guards.records)


def _canonical_sent(request) -> str:
    """The canonical form of what one request carried: chat messages as [role, content] pairs, or the texts."""
    body = request.json
    items = [[m["role"], m["content"]] for m in body["messages"]] if "messages" in body else list(body["input"])
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


@pytest.mark.parametrize("name", list(OPERATIONS_SENT))
def test_payload_digest_is_tied_to_the_payload(world, name):
    _task, _model, make, invoke = OPERATIONS_SENT[name]
    reference = MemoryGuards()
    digests = []
    for text in ("premier texte propre", "deuxieme texte propre"):
        guards = SpyGuards()
        luna = world.server()
        rt = world.runtime({"lunaroute": luna}, guards=guards)
        with use_runtime(rt):
            invoke(make(text))
        assert len(luna.requests) == 1 and len(guards.records) == 1
        recorded = guards.records[0].payload_digest
        assert recorded == reference.digest(_canonical_sent(luna.requests[0]))  # tied to what was sent
        digests.append(recorded)
    assert digests[0] != digests[1]  # a different payload, a different digest


def test_fallback_to_second_external_model_is_rescanned(world):
    luna = world.server(openai_handler({"luna-chat": Respond(status=503), "*": "ok"}))
    guards = SpyGuards()
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    with use_runtime(rt):
        result = generate(gen("proc.gen2_only", text=f"client {CIN}", level="internal"))
    assert result.usage.model == "lunaroute.chat2"
    assert [r.model for r in guards.records] == ["lunaroute.chat", "lunaroute.chat2"]
    assert {req.model for req in guards.scan_requests} >= {"lunaroute.chat", "lunaroute.chat2"}
    assert luna.request_count() == 2 and leaks([luna]) == []
    assert [json.loads(r.body)["model"] for r in luna.requests] == ["luna-chat", "luna-chat-2"]


def test_scan_refusal_falls_back_to_local(world):
    luna, olla = world.server(), world.server()
    guards = SpyGuards()
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards)
    with use_runtime(rt):
        result = generate(gen("proc.gen", text=f"offre de {AMOUNT}", level="internal"))
    assert result.usage.model == "ollama.chat" and result.usage.fallback_used
    assert luna.request_count() == 0 and olla.request_count() == 1
    assert f"offre de {AMOUNT}" in sent_strings(olla)  # the local model got the ORIGINAL text
    assert guards.records == [] and guards.calls["record"] == 0  # and nothing was recorded as leaving
    kinds = [(r.model, r.error_kind) for r in world.rows(rt) if r.outcome == "failed"]
    assert kinds == [("lunaroute.chat", "scan_refused")]


def test_local_destination_writes_no_record_and_is_not_scanned(world):
    olla = world.server()
    guards = SpyGuards()
    rt = world.runtime({"ollama": olla}, guards=guards)
    secret = f"{BIDDER} {AMOUNT} {CIN} {PERSON}"
    known = KnownValues(bidders=[BIDDER], persons=[PERSON])
    with use_runtime(rt):
        generate(GenerateRequest(task="proc.only_ollama", messages=[msg("user", secret, "confidential")], known=known))
        decide(DecideRequest(task="proc.pick_ollama", messages=[msg("user", secret, "confidential")],
                             options=[f"Retenir {BIDDER}", "Rejeter"], options_level="confidential", known=known))
        embed(EmbedRequest(task="proc.emb_ollama", texts=[secret], level="confidential", known=known))
    assert olla.request_count() == 3
    assert sum(guards.calls.values()) == 0 and guards.records == [] and guards.scanned == []
    assert all(secret in s or BIDDER in s for s in sent_strings(olla))  # the original text, untouched
    assert secret in sent_strings(olla)[0]


def test_record_failure_sends_nothing(world):
    luna = world.server()
    guards = MemoryGuards()
    guards.fail_record = True
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(gen("proc.only_luna", text=f"client {CIN}", level="internal"))
    assert luna.request_count() == 0 and guards.records == [] and guards.calls["record"] == 1
    # a refused record (not unavailable) sends nothing either, and a failing digest neither
    for switch, error in (("fail_record", "refused"), ("fail_digest", "unavailable")):
        luna = world.server()
        guards = MemoryGuards()
        setattr(guards, switch, True)
        if error == "refused":
            guards.fail_with = GuardsRefused
        rt = world.runtime({"lunaroute": luna}, guards=guards)
        with use_runtime(rt), pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna"))
        assert luna.request_count() == 0, switch


def test_record_hang_is_bounded_and_sends_nothing(world):
    luna = world.server()
    guards = MemoryGuards()
    guards.hang_record_s = 5
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    started = time.monotonic()
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(gen("proc.only_luna"))
    assert time.monotonic() - started < BOUND
    assert luna.request_count() == 0 and guards.records == []


def test_breaker_opens_and_local_still_serves(world):
    luna, olla = world.server(), world.server()
    guards = MemoryGuards()
    guards.fail_record = True
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards)
    with use_runtime(rt):
        first = generate(gen("proc.gen"))
    assert first.usage.model == "ollama.chat" and rt.guard_runner.breaker_open()
    assert rt.scan_runner.breaker_open() is False
    before = dict(guards.calls)
    started = time.monotonic()
    with use_runtime(rt):
        second = generate(gen("proc.gen"))
    assert second.usage.model == "ollama.chat" and time.monotonic() - started < BOUND
    # the open store breaker called the store-backed guards no more; the scan lane ran again
    assert all(guards.calls.get(name, 0) == before.get(name, 0) for name in ("digest", "record", "pseudonymise", "restore"))
    assert guards.calls["redact"] > before["redact"] and guards.calls["scan"] > before["scan"]
    assert luna.request_count() == 0 and olla.request_count() == 2
    # a call whose chain is local only is not affected at all: no guards call on either lane
    after = dict(guards.calls)
    with use_runtime(rt):
        assert generate(gen("proc.only_ollama")).usage.model == "ollama.chat"
    assert dict(guards.calls) == after


# -- the two guards lanes: a store failure never hides a later scan ------------------------------------------


def test_store_failure_does_not_hide_a_later_scan_finding(world):
    luna = world.server()
    guards = MemoryGuards()
    guards.fail_record = True
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_luna", text="client sans donnee", level="internal"))
        assert luna.request_count() == 0 and rt.guard_runner.breaker_open()
        with pytest.raises(PolicyBlocked):
            generate(gen("proc.only_luna", text=f"offre de {AMOUNT}", level="internal"))
    assert guards.calls["record"] == 1  # only the first call's
    assert luna.request_count() == 0


def test_scan_finding_is_blocked_before_the_egress_store(world):
    """Step 2 (scan) comes before step 3 (egress record): a finding never touches the store. May already pass."""
    luna = world.server()
    guards = MemoryGuards()
    guards.fail_record = True
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    with use_runtime(rt), pytest.raises(PolicyBlocked):
        generate(gen("proc.only_luna", text=f"offre de {AMOUNT}", level="internal"))
    assert guards.calls.get("record", 0) == 0 and luna.request_count() == 0


def test_store_breaker_leaves_the_scan_lane_closed(world):
    luna = world.server()
    guards = MemoryGuards()
    guards.fail_record = True
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(gen("proc.only_luna", text="client sans donnee", level="internal"))
    assert rt.guard_runner.breaker_open() is True
    assert rt.scan_runner.breaker_open() is False


def test_scan_hang_opens_only_the_scan_breaker_and_sends_nothing(world):
    luna = world.server()
    guards = MemoryGuards()
    guards.hang_scan_s = 5
    rt = world.runtime({"lunaroute": luna}, guards=guards)
    world.set_runner(rt, lane="scan", timeout_s=0.3)
    started = time.monotonic()
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(gen("proc.only_luna"))
    assert time.monotonic() - started < BOUND
    assert luna.request_count() == 0
    assert rt.scan_runner.breaker_open() is True
    assert rt.guard_runner.breaker_open() is False


# -- G1b, K1: the cache ----------------------------------------------------------------------------------


def test_scan_refusal_with_cache_enabled_does_no_io(world):
    luna = world.server()
    guards, cache = MemoryGuards(), RecordingCache()
    rt = world.runtime({"lunaroute": luna}, guards=guards, cache=cache)
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(PolicyBlocked):
            generate(gen("proc.only_luna", text=f"offre de {AMOUNT}", level="internal"))
    assert cache.calls == []
    assert connects(audit) == [] and luna.request_count() == 0
    assert all(guards.calls[name] == 0 for name in ("digest", "record", "pseudonymise", "restore"))
    outcomes = sorted((r.outcome, r.error_kind) for r in world.rows(rt))
    assert outcomes == [("blocked", None), ("failed", "scan_refused")]


def test_text_raised_by_screen_is_never_cached_even_when_local_serves(world):
    luna, olla = world.server(), world.server()
    cache = RecordingCache()
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, cache=cache)
    with use_runtime(rt):
        for _ in range(2):
            assert generate(gen("proc.gen", text=f"offre de {AMOUNT}", level="internal")).usage.model == "ollama.chat"
    assert cache.calls == []
    assert olla.request_count() == 2 and luna.request_count() == 0


def test_redacted_call_neither_reads_nor_writes_the_cache(world):
    luna = world.server()
    cache = RecordingCache()
    rt = world.runtime({"lunaroute": luna}, cache=cache)
    with use_runtime(rt):
        generate(gen("proc.only_luna", text=f"client {CIN}", level="public"))
    assert cache.calls == [] and luna.request_count() == 1 and leaks([luna]) == []


def test_clean_call_is_still_cached(world):
    luna = world.server()
    cache = RecordingCache()
    rt = world.runtime({"lunaroute": luna}, cache=cache)
    with use_runtime(rt):
        first = generate(gen("proc.only_luna", text="client sans donnee"))
        second = generate(gen("proc.only_luna", text="client sans donnee"))
    assert luna.request_count() == 1 and first.usage.cached is False and second.usage.cached is True
    assert cache.calls == ["get", "set", "get"]


# -- F1: a failed pre-flight -----------------------------------------------------------------------------

CAUSES = ["timeout", "busy", "breaker", "redaction_refused", "scan_failure_code"]


def induce(world, rt, guards, cause: str) -> None:
    if cause == "timeout":
        world.set_runner(rt, lane="scan", timeout_s=0.3)
        guards.hang_redact_s = 5
    elif cause == "busy":
        world.set_runner(rt, lane="scan", workers=1, timeout_s=30.0)
        world.block_worker(rt, lane="scan")
    elif cause == "breaker":
        def failing():
            raise GuardsUnavailable("down")

        with pytest.raises(ProviderError):
            rt.scan_runner.run(failing, call_deadline=rt.clock() + 10)
        assert rt.scan_runner.breaker_open()
    elif cause == "redaction_refused":
        guards.refuse_redact = True
    else:
        guards.scan_failure_codes = [["scanner_error"]]


@pytest.mark.parametrize("cause", CAUSES)
def test_preflight_failure_drops_external_models_and_skips_cache(world, cause):
    luna, olla = world.server(), world.server()
    guards, cache = MemoryGuards(), RecordingCache()
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards, cache=cache)
    induce(world, rt, guards, cause)
    with use_runtime(rt):
        result = generate(gen("proc.gen"))
    assert result.usage.model == "ollama.chat" and olla.request_count() == 1
    assert luna.request_count() == 0 and cache.calls == []
    rows = world.rows(rt)
    first = [r for r in rows if r.attempt == 0]
    assert len(first) == 1 and first[0].outcome == "failed" and first[0].provider is None and first[0].model is None
    assert first[0].error_kind in {"guard_unavailable", "guard_refused"}


def test_preflight_failure_without_local_model_is_refused_without_io(world):
    for cause in CAUSES:
        luna = world.server()
        guards, cache = MemoryGuards(), RecordingCache()
        rt = world.runtime({"lunaroute": luna}, guards=guards, cache=cache)
        induce(world, rt, guards, cause)
        started = time.monotonic()
        with use_runtime(rt), NetworkAudit() as audit:
            with pytest.raises(NoModelAvailable):
                generate(gen("proc.only_luna"))
        assert time.monotonic() - started < BOUND, cause
        assert luna.request_count() == 0 and cache.calls == [] and connects(audit) == [], cause
        assert guards.calls["record"] == 0, cause


def _raising_for_lunaroute(monkeypatch):
    """Make the builder raise for a non-local model (the pre-flight builds with the untransformed request)."""
    real = service._builder

    def wrapped(request, operation):
        inner = real(request, operation)

        def build(model, sources):
            if model.provider == "lunaroute":
                raise RuntimeError("builder failure")
            return inner(model, sources)

        return build

    monkeypatch.setattr(service, "_builder", wrapped)


def test_preflight_fails_closed_when_a_builder_raises(world, monkeypatch):
    _raising_for_lunaroute(monkeypatch)
    luna, olla = world.server(), world.server()
    guards, cache = SpyGuards(), RecordingCache()
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards, cache=cache)
    with use_runtime(rt):
        result = generate(gen("proc.gen"))
    assert result.usage.model == "ollama.chat" and olla.request_count() == 1
    assert luna.request_count() == 0 and cache.calls == [] and guards.records == []
    f1 = f1_rows(world.rows(rt))
    assert len(f1) == 1 and f1[0].error_kind == "guard_refused" and f1[0].provider is None and f1[0].model is None
    luna = world.server()
    rt = world.runtime({"lunaroute": luna}, guards=SpyGuards(), cache=cache)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(gen("proc.only_luna"))
    assert luna.request_count() == 0 and cache.calls == []


def test_cache_key_ignores_known_values_on_an_all_local_chain(world):
    olla = world.server()
    cache = RecordingCache()
    rt = world.runtime({"ollama": olla}, cache=cache)
    with use_runtime(rt):
        first = generate(gen("proc.only_ollama", known=KnownValues(bidders=["Societe Fictive Alpha"])))
        second = generate(gen("proc.only_ollama", known=KnownValues(bidders=["Societe Fictive Beta"])))
    assert first.usage.cached is False and second.usage.cached is True
    assert olla.request_count() == 1 and cache.calls == ["get", "set", "get"]


def test_guard_skipped_attempts_write_no_meter_row(world):
    luna, olla = world.server(), world.server()
    guards = FailsOnNthScan(1, "input_too_complex")
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards)
    with use_runtime(rt):
        generate(gen("proc.gen2"))  # lunaroute.chat fails with a code, lunaroute.chat2 is skipped, ollama serves
    rows = sorted((r.model, r.outcome, r.error_kind) for r in world.rows(rt))
    assert rows == [("lunaroute.chat", "failed", "guard_refused"), ("ollama.chat", "ok", None)]


def test_outbound_holder_hides_its_payload_from_repr():
    holder = service._Outbound(outbound=["secret-payload-text"], sent_options=("secret-option",), prepared=None,
                               require_local=False)
    assert "secret" not in repr(holder) and "secret" not in str(holder)


# -- R1: restoration only for the reply of a send ---------------------------------------------------------


def test_local_reply_is_returned_after_guards_fail_post_issue(world):
    luna = world.server()
    olla = world.server(openai_handler({"*": "reply:Reponse locale [BIDDER_A] intacte"}))
    guards = MemoryGuards()
    guards.fail_record = True  # pseudonymise issues its mappings, then the record fails and opens the breaker
    rt = world.runtime({"lunaroute": luna, "ollama": olla}, guards=guards)
    with use_runtime(rt):
        result = generate(GenerateRequest(task="proc.pseudo_gen_fb", messages=[msg("user", f"Offre de {BIDDER}")],
                                          known=KnownValues(bidders=[BIDDER])))
    assert guards.calls["pseudonymise"] >= 1
    assert result.text == "Reponse locale [BIDDER_A] intacte"  # returned as is, never restored
    assert guards.calls["restore"] == 0 and luna.request_count() == 0
    assert f"Offre de {BIDDER}" in sent_strings(olla)  # the local model got the original text


# -- L1: unscanned text only reaches an address verified local ------------------------------------------


def test_local_by_name_resolving_remote_sends_nothing_even_when_public(world):
    cert = make_cert(world.tmp_path, dns=("localhost",), ips=("127.0.0.1",))
    server = world.server(tls=cert)
    url = f"https://localhost:{server.port}"
    context = ssl.create_default_context(cafile=str(cert[0]))  # trusts the throwaway certificate

    def runtime_resolving_to(address):
        rt = world.runtime({"ollama": url}, guards=SpyGuards())
        names = rt.settings.local_host_names
        client = GuardedHttpClient(is_local=lambda host, addresses: addresses_are_local(host, addresses, names),
                                   resolver=resolver_to(address), ssl_context=context)
        rt.adapters["ollama"] = OpenAICompatAdapter("ollama", url, client, None, require_key=False)
        return rt

    rt = runtime_resolving_to("203.0.113.9")
    with use_runtime(rt), NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_ollama"))  # a public text, so only the address can stop it
    assert connects(audit) == [] and audit.connects_to(server.port) == []
    assert server.request_count() == 0
    assert [r.error_kind for r in world.rows(rt) if r.outcome == "failed"] == ["not_local"]
    # positive control: the same call, the name resolving to loopback, is served over TLS
    rt = runtime_resolving_to("127.0.0.1")
    with use_runtime(rt), NetworkAudit() as audit:
        assert generate(gen("proc.only_ollama")).text == "ok-reply"
    assert audit.connects_to(server.port) != [] and server.request_count() == 1


# -- G9: nothing in logs, errors or meter rows -----------------------------------------------------------


def test_no_marker_in_logs_errors_or_meter_rows(world, caplog):
    caplog.set_level(logging.DEBUG)  # root, and the `afi` tree that the module's loggers hang under
    caplog.set_level(logging.DEBUG, logger="afi")
    raised: list[BaseException] = []
    runtimes = []
    everything = f"{CIN} {CIN_FORMS['cin-spaced']} {CIN_FORMS['cin-hyphen']} {CIN_FORMS['cin-arabic']} {AMOUNT} {BIDDER} {PERSON}"
    known = KnownValues(bidders=[BIDDER], persons=[PERSON])

    def scenario(operation, *, guards=None, servers=None, **kwargs):
        luna, olla = world.server(), world.server()
        rt = world.runtime(servers or {"lunaroute": luna, "ollama": olla}, guards=guards, **kwargs)
        runtimes.append(rt)
        try:
            with use_runtime(rt):
                operation()
        except Exception as exc:  # noqa: BLE001 - collected, then checked for leaks
            raised.append(exc)

    def g(task, **kw):
        return GenerateRequest(task=task, messages=[msg("user", everything)], known=known, **kw)

    scenario(lambda: generate(g("proc.only_luna")))  # refused (scan_refused then PolicyBlocked)
    scenario(lambda: generate(g("proc.gen")))  # falls back to the local model
    scenario(lambda: generate(GenerateRequest(task="proc.only_luna", messages=[msg("user", f"client {CIN} {PERSON}")],
                                              known=KnownValues(persons=[PERSON]))))  # redacted and sent
    scenario(lambda: generate(g("proc.pseudo_gen")), guards=MemoryGuards(amounts=(AMOUNT,)))
    scenario(lambda: generate(g("proc.pseudo_gen_fb")), guards=_failing(record=True))
    scenario(lambda: list(stream(g("proc.stream"))))
    scenario(lambda: stream(g("proc.pseudo_stream")))
    scenario(lambda: decide(DecideRequest(task="proc.pick", messages=[msg("user", everything)],
                                          options=[f"Retenir {BIDDER}", AMOUNT], options_level="internal",
                                          known=known)))
    scenario(lambda: embed(EmbedRequest(task="proc.emb_luna", texts=["0000", "0000", AMOUNT], level="internal",
                                        known=known)))
    scenario(lambda: generate(g("proc.gen")), guards=_failing(redact=True))
    scenario(lambda: generate(g("proc.gen")), guards=_hanging(scan=5))
    scenario(lambda: generate(g("proc.gen")), guards=_forced_failure())
    scenario(lambda: generate(GenerateRequest(task="proc.only_luna", messages=[msg("user", "x" * 270_000)])))

    assert any(isinstance(e, PolicyBlocked) for e in raised) and any(isinstance(e, NoModelAvailable) for e in raised)
    assert any(r.name.startswith("afi.inference") for r in caplog.records)  # the logs were really captured
    formatter = logging.Formatter()
    for record in caplog.records:
        text = formatter.format(record) + str(record.msg) + repr(record.args)
        assert leaks_in_text(text) == [], record.name
    for exc in raised:
        assert leaks_in_text(str(exc) + repr(exc) + "".join(traceback.format_exception(exc))) == []
    for rt in runtimes:
        for row in world.rows(rt):
            assert leaks_in_text(repr(row) + row.model_dump_json()) == []


def leaks_in_text(text: str) -> list[str]:
    """The full markers in a log line, error text or row. The bare digit runs are left out: a traceback quotes
    the test's own source lines, which spell them out."""
    low = text.casefold()
    return [m for m in MARKERS if m not in ("0000", "9999") and (m in text or m.casefold() in low)]


def _failing(**switches):
    guards = MemoryGuards()
    for name, value in switches.items():
        setattr(guards, f"fail_{name}" if name != "redact" else "refuse_redact", value)
    return guards


def _hanging(**seconds):
    guards = MemoryGuards()
    for name, value in seconds.items():
        setattr(guards, f"hang_{name}_s", value)
    return guards


def _forced_failure():
    guards = MemoryGuards()
    guards.scan_failure_codes = [["input_too_complex"]]
    return guards


# -- the leak check does not read the server's own port as a marker ---------------------------------------

PORT_FAMILIES = {"nines": (49999, 39999, 59999), "zeros": (50000, 40000)}


def server_on_port_of(world, family: str) -> FakeHTTPServer:
    for port in PORT_FAMILIES[family]:
        try:
            return world.server(port=port)
        except OSError:
            continue
    pytest.fail(f"none of the ports {PORT_FAMILIES[family]} could be bound")


EMPTY_INPUT = b'{"input": []}'


def raw_request(server, headers: dict[str, str], body: bytes = EMPTY_INPUT) -> None:
    """One raw HTTP request, headers exactly as given (nothing added, nothing normalised)."""
    head = "POST /v1/embeddings HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    with socket.create_connection((server.host, server.port), timeout=5) as sock:
        sock.sendall(head.encode("latin-1") + b"\r\n" + body)
        sock.settimeout(5)
        sock.recv(65_536)


@pytest.mark.parametrize("family", PORT_FAMILIES)
def test_clean_request_on_a_port_made_of_marker_digits_is_not_a_leak(world, family):
    server = server_on_port_of(world, family)
    rt = world.runtime({"lunaroute": server}, guards=MemoryGuards(amounts=tuple(AMOUNT_FORMS.values())))
    request = build_request("generate-user", "proc.only_luna", CIN, None)
    with use_runtime(rt):
        call("generate-user", request)
    assert server.request_count() == 1
    assert str(server.port) in server.requests[0].headers["host"]
    assert leaks([server]) == []


def test_a_marker_in_a_host_that_is_not_the_servers_own_address_is_a_leak(world):
    server = server_on_port_of(world, "nines")
    raw_request(server, {"Host": f"{server.host}:{server.port}9999", "Content-Length": str(len(EMPTY_INPUT))})
    assert "9999" in leaks([server])


def test_a_marker_in_a_content_length_that_does_not_match_the_body_is_a_leak(world):
    server = server_on_port_of(world, "zeros")
    honest = str(len(EMPTY_INPUT))
    raw_request(server, {"Host": f"{server.host}:{server.port}", "Content-Length": honest})
    assert leaks([server]) == []  # the honest length is not read as a marker
    raw_request(server, {"Host": f"{server.host}:{server.port}", "Content-Length": "00000" + honest})
    assert "0000" in leaks([server])


def test_a_marker_in_a_body_is_a_leak_on_the_port_of_nines(world):
    server = server_on_port_of(world, "nines")
    body = json.dumps({"input": [f"montant {AMOUNT}"]}).encode()
    raw_request(server, {"Host": f"{server.host}:{server.port}", "Content-Length": str(len(body))}, body=body)
    assert "9999" in leaks([server])
