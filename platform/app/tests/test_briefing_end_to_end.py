"""The briefing assistant through the real inference contract, gate and meter, with the in-process fake adapter.

No network, no real model: the fake model is scripted, each call (route decision, then draft, then redraft) takes
the next entry. `proc_or` and `proc_contracts` answers are invented and set on their contract modules. Every
tender, reference, name and amount here is invented.
"""
import re
from datetime import date, datetime

import pytest
from langchain_core import globals as lc_globals
from langchain_core.tracers import context as tracer_context

from app.api import app
from kernel.config import InferenceSettings, Settings, get_settings
from modules.agent.contract import TRACING_ENV_VARS, AgentRequest
from modules.agent.contract import run as run_agent
from modules.identity.testing import signed_in_client
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, http_model, write_registry
from modules.proc_assistant import briefing, code_answer, service
from modules.proc_assistant.contract import BriefingRequest
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import Alert, StoredAlert, TenderLot
from modules.proc_drafts import contract as drafts
from modules.proc_or import contract as or_contract
from modules.proc_or.contract import (
    CriticalPathResult, LotRisk, LotRiskFailure, LotRiskStep, LotRiskStepBatch, ORSettings, RunInfo, ScheduleResult,
    TenderRisk, WhatIfResult,
)

AS_OF = date(2026, 11, 27)
J120 = date(2026, 12, 20)
DECISION_INSTRUCTION = "Choose exactly one of the following options."
TASKS = ("proc.briefing_route", "proc.briefing_bind", "proc.briefing_draft")
ROUTE_LETTER = {"at_risk": "A", "tender": "B", "save_tender": "C", "save_all": "D", "schedule": "E",
                "what_if": "F", "alerts": "G", "portfolio": "H", "execution_status": "I", "reminder_help": "J",
                "out_of_scope": "K"}
QUESTION = "Quels marchés sont à risque ?"
QUESTION_AR = "ما هي الأقساط المعرضة للخطر ؟"
# confidential values of the invented tenders: none may ever reach a prompt
AWARDEE = "Société Zéphyr Fictive"
OBJECT = "Fourniture de pupitres invisibles"
AMOUNT = "7654321.5"
REFERENCE = "REF-ZX-0042"


class RecordingAdapter(FakeAdapter):
    """A FakeAdapter that keeps every message list it is asked to send."""

    def __init__(self, script=None):
        super().__init__(script)
        self.sent: list[list[str]] = []

    def chat(self, call, budget):
        self.sent.append([m.content for m in call.messages])
        return super().chat(call, budget)


@pytest.fixture(autouse=True)
def clean_tracing(monkeypatch):
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)
    monkeypatch.setattr(tracer_context, "_configure_hooks", list(tracer_context._configure_hooks))
    monkeypatch.setattr(lc_globals, "_debug", False, raising=False)
    monkeypatch.setattr(lc_globals, "_verbose", False, raising=False)


@pytest.fixture
def harness(tmp_path):
    runtimes = []

    def build(models, script=None, adapters=None):
        tasks = [
            {"task": TASKS[0], "operation": "decide", "priority": "live", "model": models[0]["id"]},
            {"task": TASKS[1], "operation": "decide", "priority": "live", "model": models[0]["id"]},
            {"task": TASKS[2], "operation": "generate", "priority": "live", "model": models[0]["id"]},
        ]
        path = write_registry(tmp_path, models, tasks)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
            live_backoff_s=0.01, background_backoff_s=0.01))
        adapter = RecordingAdapter(script)
        sink = MemorySink()
        rt = build_runtime(settings, adapters=adapters or {"fake": adapter},
                           meter=AsyncMeter(sink, flush_interval_s=0.05))
        rt.test_adapter, rt.test_sink = adapter, sink
        runtimes.append(rt)
        return rt

    yield build
    for rt in runtimes:
        shutdown(rt, timeout_s=0.5)


def scripted(harness, *entries):
    return harness([fake_model("fake.main", clearance="confidential", decide_mode="verbalized")],
                   {"fake.main": list(entries)})


# ---- invented proc_or and proc_contracts answers ---------------------------------------------------------------
def risk_of(n, risk, idx=None, step="under_evaluation", days_left=30, flags=(), status="under_evaluation"):
    return LotRisk(lot_id=f"{n}.{idx}" if idx else str(n), n=n, lot=OBJECT, status=status, j120=J120,
                   days_left=days_left, risk=risk, simulated=True, label="simulé", current_step=step,
                   elapsed_days=10, flags=list(flags))


def run_info():
    return RunInfo(as_of=AS_OF, n_runs=100, seed=42, assumptions=[], data_anomalies=[], observed_samples={},
                   settings=ORSettings(n_runs=100))


class World:
    def __init__(self):
        self.risks = [risk_of(901, 0.62, "1"), risk_of(902, 0.81)]

    @staticmethod
    def path_of(r):
        return CriticalPathResult(lot_id=r.lot_id, n=r.n, status=r.status, critical_path=[], steps=[],
                                  projected_signature=None, j120=J120, slack_days=None, bottleneck_step=None,
                                  remaining_bottleneck_step="under_evaluation")

    def tender(self, n, settings=None):
        lots = [r for r in self.risks if r.n == n]
        if not lots:
            return None
        return TenderRisk(n=n, risk=None, lots=lots, critical_paths=[self.path_of(r) for r in lots],
                          run=run_info())

    def batch(self, lot_ids, settings=None, lots=None, as_of=None):
        known = {r.lot_id: r for r in self.risks}
        steps = [LotRiskStep(lot_id=i, risk=known[i], critical_path=self.path_of(known[i])
                             if known[i].status in or_contract.OPEN_STATUSES else None)
                 for i in lot_ids if i in known]
        failed = [LotRiskFailure(lot_id=i, error="not_found") for i in lot_ids if i not in known]
        return LotRiskStepBatch(lots=steps, failed=failed, run_info=run_info())


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(or_contract, "lot_risks_and_steps", w.batch)
    monkeypatch.setattr(or_contract, "tender_risk", w.tender)
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [])
    monkeypatch.setattr(or_contract, "save_all", lambda threshold=0.5, settings=None, as_of=None: [])
    schedule = ScheduleResult(solver_status="OPTIMAL", assignments=[], expired_count=0, expired_weight_kdt=0,
                              total_weighted_waiting=0, already_expired=[], session_load=[], run=run_info())
    monkeypatch.setattr(or_contract, "schedule", lambda request: schedule)
    monkeypatch.setattr(or_contract, "what_if", lambda request: WhatIfResult(
        as_of=AS_OF, risk_threshold=0.5, lots=[], expected_expirations_old=1.0, expected_expirations_new=1.0,
        saved_by_risk=[], saved_by_schedule=[], old_schedule=schedule, new_schedule=schedule))
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [
        TenderLot(id="901.1", n=901, reference=REFERENCE, object=OBJECT, awardee=AWARDEE,
                  amount_tnd=float(AMOUNT), status="under_evaluation")])
    return w


@pytest.fixture
def at_risk_world(world, monkeypatch):
    """`world`, with a lot in the portfolio for every invented risk: for the tests that need at-risk lines of lots
    other than 901.1. It changes the open-lot count, so no test counting open lots uses it."""
    confidential = TenderLot(id="901.1", n=901, reference=REFERENCE, object=OBJECT, awardee=AWARDEE,
                             amount_tnd=float(AMOUNT), status="under_evaluation")
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [confidential] + [
        TenderLot(id=r.lot_id, n=r.n, status=r.status) for r in world.risks if r.lot_id != "901.1"])
    return world


def ask(rt, question=QUESTION, roles=("director_general",), **request):
    with use_runtime(rt):
        return service.brief(BriefingRequest(question=question, **request), actor_id="u-e2e",
                             actor_roles=frozenset(roles))


def lines_of(language="fr"):
    from modules.proc_assistant import tools
    out = tools.lots_at_risk(language=language)
    return out.summary, [i.line for i in out.items]


def good_draft(language="fr"):
    summary, lines = lines_of(language)
    tokens = "\n".join(f"⟦F{i}⟧" for i in range(1, len(lines) + 2))
    return f"reply:Voici la situation.\n{tokens}\nÀ traiter en priorité."


def rendered(language, header_key):
    summary, lines = lines_of(language)
    from modules.proc_assistant.tools import BriefingLine, BriefingOutput
    return code_answer.render(BriefingOutput(summary=summary, items=[BriefingLine(line=x) for x in lines]),
                              language, header_key)


OPTION_LINE = re.compile(r"^\[[A-Z]\] (.*)$")


def agent_messages(rt) -> list[str]:
    """Every message the agent put in a request; of a decision, only the option texts the agent wrote."""
    out: list[str] = []
    for call in rt.test_adapter.sent:
        for text in call:
            if text.startswith(DECISION_INSTRUCTION):
                out += [m.group(1) for line in text.split("\n") if (m := OPTION_LINE.match(line))]
            else:
                out.append(text)
    return out


# ---- the numbering the other tests rely on ----------------------------------------------------------------------
def test_token_numbering_summary_first_then_lines(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft())
    with use_runtime(rt):
        reply = run_agent(briefing.build_spec("fr", can_read_risk=True), AgentRequest(
            question=QUESTION, language="fr", level="confidential", context={"language": "fr"}))
    summary, lines = lines_of()
    assert reply.outcome == "answered"
    by_token = {f.token: f for f in reply.facts if f.source == "tool"}
    assert by_token["⟦F1⟧"].path == "summary" and by_token["⟦F1⟧"].display == summary
    for i, line in enumerate(lines, start=2):
        assert by_token[f"⟦F{i}⟧"].path == "items.line" and by_token[f"⟦F{i}⟧"].display == line


# ---- answers ----------------------------------------------------------------------------------------------------
def test_at_risk_answer_lists_risk_and_blocking_step(harness, at_risk_world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft())
    reply = ask(rt)
    summary, lines = lines_of()
    assert reply.outcome == "answered" and reply.model_written is True and reply.route == "at_risk"
    assert reply.grounding_problems == [] and reply.draft is None and reply.language == "fr"
    assert summary in reply.text and len(lines) == 2
    for line in lines:
        assert line in reply.text
    assert "risque 81 % (simulé)" in reply.text and "risque 62 % (simulé)" in reply.text
    assert "étape bloquante" in reply.text and "J120 le 2026-12-20" in reply.text
    rt.meter.flush(2.0)
    assert {r.task for r in rt.test_sink.rows} == {TASKS[0], TASKS[2]}


@pytest.mark.parametrize("language, question, word", [
    ("fr", QUESTION, "Trois marchés sont à risque."), ("ar", QUESTION_AR, "ثلاث صفقات معرضة للخطر.")])
def test_number_word_reply_is_replaced_by_code_answer(harness, world, language, question, word):
    _, lines = lines_of(language)
    tokens = "\n".join(f"⟦F{i}⟧" for i in range(1, len(lines) + 2))
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", f"reply:{word}\n{tokens}")
    reply = ask(rt, question, language=language)
    assert reply.outcome == "code_answer" and reply.model_written is False
    assert "number_word" in reply.grounding_problems
    assert reply.text == rendered(language, "rejected")


def test_unknown_tender_number_repeated_in_reply_is_rejected(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['tender']}", "reply:Le marché ⟦F1⟧ est signé. ⟦F2⟧")
    reply = ask(rt, "Où en est l'AO 999 ?")
    assert reply.outcome == "code_answer" and reply.model_written is False
    assert "user_number_in_reply" in reply.grounding_problems
    assert "AO 999 : marché introuvable" in reply.text
    assert "est signé" not in reply.text


def test_unit_word_after_value_is_rejected(harness, world):
    _, lines = lines_of()
    tail = "\n".join(f"⟦F{i}⟧" for i in range(2, len(lines) + 2))
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", f"reply:Voici la situation.\n⟦F1⟧ jours\n{tail}")
    reply = ask(rt)
    assert reply.outcome == "code_answer" and "unit_after_value" in reply.grounding_problems
    assert reply.text == rendered("fr", "rejected")


def test_single_word_between_values_is_rejected(harness, world):
    _, lines = lines_of()
    tail = "\n".join(f"⟦F{i}⟧" for i in range(3, len(lines) + 2))
    draft = f"reply:Voici la situation.\n⟦F1⟧ puis ⟦F2⟧\n{tail}"
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", draft)
    reply = ask(rt)
    assert reply.outcome == "code_answer" and "word_between_values" in reply.grounding_problems
    assert reply.text == rendered("fr", "rejected")


def test_rejected_reply_is_never_delivered_in_part(harness, world):
    _, lines = lines_of()
    tokens = "\n".join(f"⟦F{i}⟧" for i in range(1, len(lines) + 2))
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}",
                  f"reply:Il existe deux soucis majeurs.\n{tokens}\nÀ traiter en priorité.")
    reply = ask(rt)
    assert reply.outcome == "code_answer" and reply.text == rendered("fr", "rejected")
    for word in ("soucis", "majeurs", "existe", "priorité"):
        assert word not in reply.text


def test_reply_omitting_a_line_is_replaced(harness, world):
    _, lines = lines_of()
    kept = "\n".join(f"⟦F{i}⟧" for i in range(1, len(lines) + 1))  # the last line's token is left out
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", f"reply:Voici la situation.\n{kept}\nÀ traiter.",
                  f"reply:Voici la situation.\n{kept}\nÀ traiter.")
    reply = ask(rt)
    assert reply.outcome == "code_answer" and reply.model_written is False
    assert reply.text == rendered("fr", "rejected") or reply.text == rendered("fr", "fallback")
    for line in lines:
        assert line in reply.text


def test_portfolio_summary_only_answer_is_accepted(harness, world):
    rt = scripted(harness, "reply:Voici la situation.\n⟦F1⟧\nÀ suivre.")
    reply = ask(rt, None, topic="portfolio")
    assert reply.outcome == "answered" and reply.model_written is True and reply.route == "portfolio"
    assert "1 lot ouvert" in reply.text and reply.grounding_problems == []
    rt.meter.flush(2.0)
    assert {r.task for r in rt.test_sink.rows} == {TASKS[2]}  # a topic routes by code: one draft call only


# ---- no local model -----------------------------------------------------------------------------------------------
def external_runtime(harness):
    external = RecordingAdapter()
    rt = harness([http_model("ext.main", clearance="internal")], adapters={"lunaroute": external})
    return rt, external


def test_no_local_model_gives_code_answer_and_no_external_call(harness, world):
    rt, external = external_runtime(harness)
    reply = ask(rt)
    assert reply.outcome == "code_answer" and reply.route == "at_risk" and reply.model_written is False
    assert reply.text == rendered("fr", "no_model")
    assert any(step.error == "PolicyBlocked" for step in reply.trace)
    assert external.calls == [] and external.sent == []
    topic_reply = ask(rt, None, topic="at_risk")
    assert topic_reply.outcome == "code_answer" and topic_reply.model_written is False
    assert topic_reply.route == "at_risk"
    for line in lines_of()[1]:
        assert line in topic_reply.text
    assert any(step.error == "PolicyBlocked" for step in topic_reply.trace)
    assert external.calls == [] and external.sent == []


def test_prompts_carry_no_confidential_value(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft(), "reply:Voici la situation.\n⟦F1⟧\nÀ suivre.",
                  f"reply:{ROUTE_LETTER['tender']}", "reply:Voici la situation.\n⟦F2⟧\n⟦F3⟧\nÀ suivre.")
    ask(rt)
    ask(rt, None, topic="portfolio")
    ask(rt, "Où en est l'AO 901 ?")
    prompts = agent_messages(rt)
    assert len(rt.test_adapter.sent) >= 4
    blob = "\n".join(prompts)
    raw = "\n".join(text for call in rt.test_adapter.sent for text in call)
    for secret in (AWARDEE, OBJECT, AMOUNT, REFERENCE, "7654321", "901", "902", "2026-12-20"):
        assert secret not in blob and secret not in raw
    outside = re.sub("⟦F[1-9][0-9]{0,2}⟧", "", blob)
    assert not any(ch.isdigit() or ch.isnumeric() for ch in outside)


# ---- no draft from a question ---------------------------------------------------------------------------------------
QUESTIONS = [
    ("at_risk", QUESTION), ("tender", "Où en est l'AO 901 ?"), ("save_tender", "Comment sauver l'AO 901 ?"),
    ("save_all", "Comment sauver tous les marchés à risque ?"),
    ("schedule", "Quel est le calendrier des commissions ?"),
    ("what_if", "Et si l'évaluation était limitée à 20 jours ?"), ("alerts", "Quelles sont les alertes ?"),
    ("portfolio", "Quel est l'état du portefeuille ?"), ("reminder_help", "Prépare une relance pour l'alerte."),
]


ACTING = ("create_draft", "reminder_from_alert", "edit_draft", "validate_draft", "discard_draft")


def spy_on_drafts(monkeypatch):
    """Record every call (any arguments) to the acting drafts functions; never raise (`brief` swallows errors)."""
    calls = []
    for name in ACTING:
        monkeypatch.setattr(drafts, name, lambda *a, _n=name, **k: calls.append(_n))
    return calls


@pytest.mark.parametrize("route, question", QUESTIONS, ids=[r for r, _ in QUESTIONS])
def test_questions_create_no_draft(harness, world, monkeypatch, route, question):
    calls = spy_on_drafts(monkeypatch)
    before = {d.id for d in drafts.list_drafts()}
    rt = scripted(harness, f"reply:{ROUTE_LETTER[route]}", "reply:Voici la situation.\n⟦F1⟧\nÀ suivre.",
                  "reply:Voici la situation.\n⟦F1⟧\nÀ suivre.")
    reply = ask(rt, question)
    assert reply.draft is None and reply.outcome != "draft_prepared"
    if route == "reminder_help":
        assert reply.route == "reminder_help" and reply.text == briefing.REMINDER_HELP["fr"]
    else:
        assert reply.route == route
    assert calls == []
    assert {d.id for d in drafts.list_drafts()} == before


def test_a_tool_that_prepares_a_reminder_is_caught_by_the_spies(harness, world, monkeypatch):
    """The mutation: the at-risk tool calls the drafts contract. `brief` swallows the error a raising spy would
    cause, so only a recording spy sees it."""
    from modules.proc_assistant import tools
    real = tools.lots_at_risk

    def mutated(language):
        drafts.reminder_from_alert(1)
        return real(language=language)
    monkeypatch.setattr(tools, "lots_at_risk", mutated)
    calls = spy_on_drafts(monkeypatch)
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft())
    ask(rt, QUESTION)
    assert calls and set(calls) == {"reminder_from_alert"}


def test_arabizi_question_gets_tunisian_prompt_and_arabic_labels(harness, world):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft("ar"))
    reply = ask(rt, "chnowa el marchés elli fihom khatar barcha ?", language="aeb")
    assert reply.language == "aeb" and reply.route == "at_risk"
    system = " ".join(text for call in rt.test_adapter.sent for text in call)
    assert "بالدارجة التونسية" in system
    summary, lines = lines_of("ar")
    assert reply.outcome == "answered" and summary in reply.text
    assert all(line in reply.text for line in lines)
    assert "طلب العروض" in reply.text and "risque" not in reply.text


# ---- through the API --------------------------------------------------------------------------------------------------
REMINDER_ALERT_ID = 9100


@pytest.fixture
def stored_alert(monkeypatch):
    alert_id = REMINDER_ALERT_ID
    now = datetime(2026, 11, 28, 9, 0)
    stored = StoredAlert(
        id=alert_id, alert_key="901.1:j120", lot_id="901.1", n=901, milestone="j120", level="overdue",
        due=date(2026, 11, 20), days_left=-8, rule_id="offer_validity_j120", kind="contractual",
        rule_status="active", source="Tracking sheet: opening + 1 + 120 days", message="invented",
        audience=["procurement_officer"], status="new", first_raised_at=now, last_seen_at=now)
    get_settings.cache_clear()
    drafts.reset_memory_store_for_tests()
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [stored])
    yield alert_id
    drafts.reset_memory_store_for_tests()
    get_settings.cache_clear()


def test_reminder_through_the_api_is_pending(monkeypatch, stored_alert):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.post("/assistant/briefing", json={"reminder_alert_id": stored_alert})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "draft_prepared" and body["model_written"] is False
    assert body["draft"]["status"] == "pending" and body["draft"]["label"] == "projet à valider"
    [stored] = drafts.list_drafts()
    assert stored.id == body["draft"]["id"] and stored.status == "pending" and stored.created_by == user.id


def test_reading_role_gets_briefing_but_not_reminder(harness, world, monkeypatch, stored_alert):
    rt = scripted(harness, "reply:Voici la situation.\n⟦F1⟧\nÀ suivre.")
    client, _ = signed_in_client(app, monkeypatch, ["finance"])
    with use_runtime(rt):
        answer = client.post("/assistant/briefing", json={"topic": "portfolio"})
    assert answer.status_code == 200 and answer.json()["outcome"] == "answered"
    refused = client.post("/assistant/briefing", json={"reminder_alert_id": stored_alert})
    assert refused.status_code == 403
    assert drafts.list_drafts() == []


# ---- the risk gate (#162) ---------------------------------------------------------------------------------------
def non_reader_letter(route):
    """The router letter of a route in the spec a role outside RISK_READERS gets: letters shift with the gate."""
    names = [r.name for r in briefing.build_spec("fr", can_read_risk=False).routes]
    return chr(ord("A") + names.index(route))


def test_non_reader_at_risk_question_is_reserved(harness, at_risk_world, monkeypatch):
    rt = scripted(harness, f"reply:{non_reader_letter('risk_reserved')}")
    client, _ = signed_in_client(app, monkeypatch, ["finance"])
    with use_runtime(rt):
        r = client.post("/assistant/briefing", json={"question": QUESTION})
    body = r.json()
    assert r.status_code == 200
    assert (body["outcome"], body["route"], body["model_written"]) == ("out_of_scope", "risk_reserved", False)
    assert body["text"] == briefing.RISK_RESERVED["fr"]
    assert not re.search(r"risque \d+ ?%", body["text"]) and "62" not in body["text"]
    assert not [step for step in body["trace"] if step["node"] == "call_tools"]
    rt.meter.flush(2.0)
    assert {row.task for row in rt.test_sink.rows} == {TASKS[0]}  # the route decision only: no draft, no tool view


@pytest.mark.parametrize("topic", ["at_risk", "tender", "save_tender", "save_all", "what_if", "schedule"])
def test_non_reader_topic_needs_no_model(harness, at_risk_world, monkeypatch, topic):
    rt = scripted(harness)  # no scripted turn: any model call fails the test below
    client, _ = signed_in_client(app, monkeypatch, ["finance"])
    with use_runtime(rt):
        r = client.post("/assistant/briefing", json={"topic": topic})
    body = r.json()
    assert r.status_code == 200
    assert (body["outcome"], body["route"], body["text"]) == ("out_of_scope", "risk_reserved",
                                                              briefing.RISK_RESERVED["fr"])
    assert rt.test_adapter.sent == []
    rt.meter.flush(2.0)
    assert rt.test_sink.rows == []


def test_reader_at_risk_question_still_answered(harness, at_risk_world, monkeypatch):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft())
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    with use_runtime(rt):
        r = client.post("/assistant/briefing", json={"question": QUESTION})
    body = r.json()
    assert r.status_code == 200 and (body["outcome"], body["route"]) == ("answered", "at_risk")
    assert "risque 62 % (simulé)" in body["text"] and "risque 81 % (simulé)" in body["text"]


def test_role_combination_reaches_risk_when_one_role_reads(harness, at_risk_world, monkeypatch):
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", good_draft())
    client, _ = signed_in_client(app, monkeypatch, ["finance", "director_general"])
    with use_runtime(rt):
        body = client.post("/assistant/briefing", json={"question": QUESTION}).json()
    assert (body["outcome"], body["route"]) == ("answered", "at_risk")


@pytest.mark.parametrize("question", ["   ", "\n\t ", "\u200b\u200b", "\u00a0\u2003", "\ufeff \u200f"])
def test_a_question_without_a_visible_character_is_422(monkeypatch, question):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.post("/assistant/briefing", json={"question": question}).status_code == 422
    assert client.post("/assistant/briefing", json={"question": question, "topic": "alerts"}).status_code == 422


def test_many_non_computable_tenders_fit_the_fact_budget(harness, at_risk_world):
    at_risk_world.risks = [risk_of(901, 0.62, "1"), risk_of(902, 0.81), risk_of(903, 0.7, "2")]
    at_risk_world.risks += [risk_of(2000 + i, None) for i in range(250)]
    summary, lines = lines_of()
    [further] = [x for x in lines if "des lots dont le risque n'est pas calculable" in x]
    tokens = "\n".join(f"⟦F{i}⟧" for i in range(1, len(lines) + 2))
    rt = scripted(harness, f"reply:{ROUTE_LETTER['at_risk']}", f"reply:Voici la situation.\n{tokens}\nÀ suivre.",
                  f"reply:Voici la situation.\n{tokens}\nÀ suivre.")
    reply = ask(rt, "Qu'est-ce qui est à risque ?")
    assert reply.outcome in ("answered", "code_answer"), (reply.outcome, reply.text)
    assert reply.outcome != "tool_failed" and further in reply.text
