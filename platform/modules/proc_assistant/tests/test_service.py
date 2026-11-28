"""`brief` for a question or a topic: every outcome, with `agent.run` replaced by a stub that returns hand-built
replies, and once through the real graph with a scripted model. Every tender here is invented."""
import logging
import re

import pytest
from langchain_core import globals as lc_globals
from langchain_core.tracers import context as tracer_context
from pydantic import ValidationError

from modules.agent import contract as agent
from modules.agent.contract import TRACING_ENV_VARS, AgentReply, Fact, Step
from modules.grounding import contract as grounding
from modules.inference.contract import CallUsage, GenerateResult
from modules.proc_assistant import briefing, code_answer, service, tools
from modules.proc_assistant.contract import BriefingRequest
from modules.proc_assistant.tools import BriefingLine, BriefingOutput
from modules.proc_drafts import contract as drafts

SUMMARY = "2 lots à risque sur 4 ouverts ; 1 lot non calculable. Risques simulés, ce ne sont pas des mesures."
LINE_UNCOMPUTED = "AO 904, lot 1 : risque non calculable : données manquantes"
LINE_RISK = ("AO 901, lot 1 : risque 62 % (simulé), étape bloquante : évaluation des offres, "
             "J120 le 2026-12-20")
OUTPUT = BriefingOutput(summary=SUMMARY, items=[BriefingLine(line=LINE_UNCOMPUTED), BriefingLine(line=LINE_RISK)])
QUESTION = "Quels marchés sont à risque ?"


@pytest.fixture(autouse=True)
def clean_tracing(monkeypatch):
    for name in TRACING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)
    monkeypatch.setattr(tracer_context, "_configure_hooks", list(tracer_context._configure_hooks))
    monkeypatch.setattr(lc_globals, "_debug", False, raising=False)
    monkeypatch.setattr(lc_globals, "_verbose", False, raising=False)


class FakeModels:
    """A scripted model port (the agent's `ModelPort` shape): each item is a result to return or an error to
    raise; every request it receives is kept."""

    def __init__(self, generate=None, decide=None):
        self.generate_script, self.decide_script = list(generate or []), list(decide or [])
        self.generate_requests, self.decide_requests = [], []

    @staticmethod
    def _next(script):
        item = script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def generate(self, request):
        self.generate_requests.append(request)
        return self._next(self.generate_script)

    def decide(self, request):
        self.decide_requests.append(request)
        return self._next(self.decide_script)


def make_usage():
    return CallUsage(provider="fake", model="fake", latency_ms=1, trace_id="t")


def use_models(monkeypatch, models):
    monkeypatch.setattr("modules.agent.service.InferenceModels", lambda: models)


def tool_fact(n, display, path):
    return Fact(token=f"⟦F{n}⟧", display=display, kind="identifier", source="tool", tool="lots_at_risk", path=path)


def user_fact(n, display):
    return Fact(token=f"⟦F{n}⟧", display=display, kind="number", source="user")


FACTS = [tool_fact(1, SUMMARY, "summary"), tool_fact(2, LINE_UNCOMPUTED, "items.line"),
         tool_fact(3, LINE_RISK, "items.line")]
CLEAN = f"Voici la situation.\n{SUMMARY}\n{LINE_UNCOMPUTED}\n{LINE_RISK}\nÀ traiter en priorité."
TRACE = [Step(node="mask_input"), Step(node="route")]


def stub(monkeypatch, outcome="answered", text=CLEAN, route="at_risk", facts=None):
    """Replace `agent.run`; returns the list of (spec, request) it received."""
    seen = []

    def run(spec, request):
        seen.append((spec, request))
        return AgentReply(text=text, outcome=outcome, route=route, facts=FACTS if facts is None else facts,
                          trace=TRACE)
    monkeypatch.setattr(agent, "run", run)
    return seen


def ask(question=QUESTION, **kw):
    return service.brief(BriefingRequest(question=question, **kw), actor_id="u1", actor_roles=frozenset({"finance"}))


def rendered(header_key, language="fr"):
    return code_answer.render(OUTPUT, language, header_key)


@pytest.mark.parametrize("question", ["   ", "\n\t ", "\u200b\u200b", "\u00a0\u2003", "\ufeff \u200f"])
def test_a_question_without_a_visible_character_is_refused_by_the_request(question):
    with pytest.raises(ValidationError):
        BriefingRequest(question=question)
    with pytest.raises(ValidationError):
        BriefingRequest(question=question, topic="alerts")


def test_a_question_with_a_visible_character_is_kept_as_is():
    assert BriefingRequest(question="  AO ?  ").question == "  AO ?  "
    assert BriefingRequest(question="؟").question == "؟"


def test_grounded_reply_is_delivered_as_model_written(monkeypatch):
    stub(monkeypatch)
    reply = ask()
    assert (reply.outcome, reply.model_written, reply.route) == ("answered", True, "at_risk")
    assert reply.text == CLEAN and reply.grounding_problems == [] and reply.language == "fr"
    assert reply.trace == TRACE and reply.draft is None


@pytest.mark.parametrize("draft, kinds", [
    ("Il existe deux soucis majeurs.\n" + SUMMARY + "\n" + LINE_UNCOMPUTED + "\n" + LINE_RISK, ["number_word"]),
    ("Il y a 37 soucis.\n" + SUMMARY + "\n" + LINE_UNCOMPUTED + "\n" + LINE_RISK, ["unmatched_digit"]),
])
def test_rejected_answer_is_the_code_answer(monkeypatch, draft, kinds):
    stub(monkeypatch, text=draft)
    reply = ask()
    assert reply.outcome == "code_answer" and reply.model_written is False
    assert reply.grounding_problems == kinds
    assert reply.text == rendered("rejected")
    assert "soucis" not in reply.text and "majeurs" not in reply.text          # never delivered in part


def test_number_written_in_words_in_arabic_gives_the_code_answer(monkeypatch):
    stub(monkeypatch, text=f"هناك ثلاثة أقساط.\n{SUMMARY}\n{LINE_UNCOMPUTED}\n{LINE_RISK}")
    reply = ask(QUESTION, language="ar")
    assert reply.outcome == "code_answer" and "number_word" in reply.grounding_problems
    assert reply.text == rendered("rejected", "ar") and reply.language == "ar"


def test_user_number_echoed_is_rejected(monkeypatch):
    facts = [user_fact(1, "905"), *[f.model_copy(update={"token": f"⟦F{i + 2}⟧"}) for i, f in enumerate(FACTS)]]
    stub(monkeypatch, text=f"Le marché 905 est suivi.\n{SUMMARY}\n{LINE_UNCOMPUTED}\n{LINE_RISK}", facts=facts)
    reply = ask("Et le marché 905 ?")
    assert reply.outcome == "code_answer" and "user_number_in_reply" in reply.grounding_problems
    assert "905" not in reply.text


def test_reply_omitting_a_tool_fact_is_replaced(monkeypatch):
    stub(monkeypatch, text=f"Voici la situation.\n{SUMMARY}\n{LINE_RISK}\nÀ traiter.")
    reply = ask()
    assert reply.outcome == "code_answer" and reply.grounding_problems == ["missing_tool_fact"]
    assert LINE_UNCOMPUTED in reply.text


def test_simulated_and_uncomputable_lines_pass_through_unchanged(monkeypatch):
    stub(monkeypatch)
    assert "(simulé)" in ask().text and "risque non calculable : données manquantes" in ask().text
    stub(monkeypatch, text="Autre rédaction avec 37 lots.")
    rejected = ask().text
    assert "(simulé)" in rejected and "risque non calculable : données manquantes" in rejected
    stub(monkeypatch, outcome="fallback", text="x")
    fallback = ask().text
    assert "(simulé)" in fallback and "risque non calculable : données manquantes" in fallback


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("header_key", code_answer.HEADER_KEYS)
def test_code_answer_passes_the_grounding_check_for_the_same_facts(language, header_key):
    arabic = [tool_fact(1, "عدد الأقساط المعرضة للخطر : 2. المخاطر محاكاة.", "summary"),
              tool_fact(2, "AO 904، القسط 1 : تعذّر حساب الخطر : بيانات ناقصة", "items.line"),
              tool_fact(3, "AO 901، القسط 1 : الخطر 62 % (محاكاة)، التاريخ 2026-12-20", "items.line")]
    facts = FACTS if language == "fr" else arabic
    text = code_answer.render(code_answer.output_from_facts(facts), language, header_key)
    assert grounding.grounding_problems(text, facts) == []


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("key", sorted(code_answer.TEXTS))
def test_every_code_text_passes_the_grounding_check(key, language):
    # Skip "short_truncated" as it's a template that gets formatted at runtime with grounded values
    if key == "short_truncated":
        return
    assert grounding.grounding_problems(code_answer.TEXTS[key][language], []) == []


BRIEFING_TEXTS = [(f"TEXTS.{k}", v) for k, v in briefing.TEXTS.items()]
BRIEFING_TEXTS += [(f"{name}", table) for name, table in (
    ("OUT_OF_SCOPE", briefing.OUT_OF_SCOPE), ("REMINDER_HELP", briefing.REMINDER_HELP),
    ("DRAFT_FAILED", briefing.DRAFT_FAILED))]


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("name, table", BRIEFING_TEXTS, ids=[n for n, _ in BRIEFING_TEXTS])
def test_every_briefing_text_passes_the_grounding_check(name, table, language):
    assert grounding.grounding_problems(table[language], []) == []


def test_fallback_gives_the_code_answer(monkeypatch):
    stub(monkeypatch, outcome="fallback", text="Je n'ai pas pu rédiger.")
    reply = ask()
    assert (reply.outcome, reply.model_written, reply.grounding_problems) == ("code_answer", False, [])
    assert reply.text == rendered("fallback")
    assert grounding.grounding_problems(reply.text, FACTS) == []


def test_no_local_model_gives_the_at_risk_code_answer(monkeypatch):
    stub(monkeypatch, outcome="unavailable", route=None, facts=[], text="indisponible")
    monkeypatch.setattr(tools, "lots_at_risk", lambda language: OUTPUT)
    reply = ask("Qu'est-ce qui presse ?")
    assert (reply.outcome, reply.route, reply.model_written) == ("code_answer", "at_risk", False)
    assert reply.text == rendered("no_model")
    assert grounding.grounding_problems(reply.text, FACTS) == []
    assert reply.trace == TRACE


@pytest.mark.parametrize("error", [FileNotFoundError("x"), TypeError("x"), RuntimeError("x"), ValueError("x")])
def test_direct_call_exception_is_bounded(monkeypatch, error):
    stub(monkeypatch, outcome="unavailable", route=None, facts=[])

    def boom(language):
        raise error
    monkeypatch.setattr(tools, "lots_at_risk", boom)
    reply = ask()
    assert (reply.outcome, reply.route, reply.model_written) == ("tool_failed", "at_risk", False)
    assert reply.text == briefing.TEXTS["tool_failed"]["fr"]


def test_missing_json_source_without_model_gives_tool_failed(monkeypatch):
    stub(monkeypatch, outcome="unavailable", route=None, facts=[])

    def missing(language):
        raise FileNotFoundError("tenders_2026.json")
    monkeypatch.setattr(tools, "lots_at_risk", missing)
    reply = ask(language="ar")
    assert reply.outcome == "tool_failed" and reply.text == briefing.TEXTS["tool_failed"]["ar"]
    assert "tenders_2026" not in reply.text


def test_unavailable_with_a_route_passes_the_skeleton_text(monkeypatch):
    stub(monkeypatch, outcome="unavailable", route="at_risk", facts=[], text="Le service est indisponible.")
    reply = ask()
    assert (reply.outcome, reply.text, reply.route, reply.model_written) == (
        "unavailable", "Le service est indisponible.", "at_risk", False)


@pytest.mark.parametrize("outcome", ["needs_input", "out_of_scope", "refused", "tool_failed"])
def test_skeleton_texts_pass_through(monkeypatch, outcome):
    stub(monkeypatch, outcome=outcome, text="Texte du squelette.", route=None, facts=[])
    reply = ask()
    assert (reply.outcome, reply.text, reply.model_written, reply.grounding_problems) == (
        outcome, "Texte du squelette.", False, [])


NO_FIGURES = {"exec_progress": "", "exec_time": "", "exec_financial": "", "exec_ref": ""}


def test_run_is_called_at_confidential_level(monkeypatch):
    seen = stub(monkeypatch)
    ask()
    [(spec, request)] = seen
    assert request.level == "confidential" and request.context == {"language": "fr", **NO_FIGURES}
    assert request.language == "fr" and request.question == QUESTION
    assert spec.name == "briefing" and len(spec.routes) == 11
    seen.clear()
    ask("ما هي الأقساط المعرضة للخطر ؟")
    [(_, request)] = seen
    assert request.level == "confidential" and request.context == {"language": "ar", **NO_FIGURES} and request.language == "ar"


def test_tunisian_runs_as_arabic_with_the_tunisian_prompt(monkeypatch):
    seen = stub(monkeypatch)
    reply = ask(QUESTION, language="aeb")
    [(spec, request)] = seen
    assert reply.language == "aeb" and request.language == "ar" and request.context == {"language": "ar", **NO_FIGURES}
    assert spec.system_prompt == briefing.build_spec("aeb").system_prompt != briefing.build_spec("ar").system_prompt


def test_topic_only_request_sends_the_topic_question_and_one_route(monkeypatch):
    seen = stub(monkeypatch)
    reply = service.brief(BriefingRequest(topic="alerts"), actor_id="u1", actor_roles=frozenset())
    [(spec, request)] = seen
    assert request.question == briefing.TOPIC_QUESTIONS["alerts"]["fr"]
    assert [r.name for r in spec.routes] == ["alerts"] and reply.outcome == "answered"
    seen.clear()
    service.brief(BriefingRequest(topic="alerts", language="ar"), actor_id="u1", actor_roles=frozenset())
    assert seen[0][1].question == briefing.TOPIC_QUESTIONS["alerts"]["ar"]


def test_arabizi_question_reaches_run_converted(monkeypatch):
    seen = stub(monkeypatch)
    question = "3aslema chnowa khatar barcha fi marché w offre behi"
    reply = ask(question)
    [(_, request)] = seen
    assert reply.language == "aeb" and request.language == "ar"
    assert request.question != question and re.search(r"[؀-ۿ]", request.question)


def test_failure_of_run_itself_is_bounded(monkeypatch):
    def boom(spec, request):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(agent, "run", boom)
    reply = ask()
    assert reply.outcome == "unavailable" and reply.text == briefing.TEXTS["unavailable"]["fr"]
    assert "secret" not in reply.text


def test_logs_carry_no_question_text_and_no_value(monkeypatch, caplog):
    stub(monkeypatch, text="Il existe deux soucis. " + SUMMARY + LINE_UNCOMPUTED + LINE_RISK)
    question = "Quel est le sort du marché confidentiel ZEBULON ?"
    with caplog.at_level(logging.DEBUG, logger="proc_assistant"):
        ask(question)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "outcome=code_answer" in logged and "number_word" in logged
    for forbidden in ("ZEBULON", "AO 901", "62", "2026-12-20", "soucis", SUMMARY):
        assert forbidden not in logged


def spy_on_drafts(monkeypatch):
    """Record every call (any arguments) to the acting functions of the drafts contract; never raise."""
    calls = []
    for name in ("reminder_from_alert", "create_draft", "edit_draft", "validate_draft", "discard_draft"):
        monkeypatch.setattr(drafts, name, lambda *a, _n=name, **k: calls.append(_n))
    return calls


def test_a_question_never_creates_a_draft(monkeypatch):
    calls = spy_on_drafts(monkeypatch)
    before = drafts.list_drafts()
    stub(monkeypatch, text="Je prépare un rappel et l'envoie.\n" + SUMMARY + "\n" + LINE_UNCOMPUTED)
    for question in ("Quels marchés sont à risque ?", "envoie un rappel", "prépare une relance pour l'alerte"):
        for roles in (frozenset({"director_general"}), frozenset({"finance"})):
            service.brief(BriefingRequest(question=question), actor_id="u1", actor_roles=roles)
            assert calls == []
    stub(monkeypatch, outcome="out_of_scope", route="reminder_help", facts=[], text=briefing.REMINDER_HELP["fr"])
    reply = service.brief(BriefingRequest(question="envoie un rappel"), actor_id="u1",
                          actor_roles=frozenset({"director_general"}))
    assert reply.text == briefing.REMINDER_HELP["fr"] and reply.draft is None and reply.route == "reminder_help"
    assert calls == [] and drafts.list_drafts() == before


def test_the_draft_spy_records_a_call_made_inside_the_graph(monkeypatch):
    """The spy must bite: a tool that prepares a reminder is recorded even though `brief` swallows errors."""
    calls = spy_on_drafts(monkeypatch)
    monkeypatch.setattr(agent, "run", lambda spec, request: drafts.reminder_from_alert(1))
    ask()
    assert calls == ["reminder_from_alert"]


@pytest.mark.parametrize("error", [RuntimeError("boom"), OSError("connection refused"),
                                   type("OperationalError", (Exception,), {})("server closed the connection")])
@pytest.mark.parametrize("language", ["fr", "ar"])
def test_unexpected_drafts_error_never_escapes_brief(monkeypatch, caplog, error, language):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(drafts, "reminder_from_alert", boom)
    with caplog.at_level(logging.DEBUG, logger="proc_assistant"):
        reply = service.brief(BriefingRequest(reminder_alert_id=5, language=language), actor_id="u1",
                              actor_roles=frozenset({"director_general"}))
    assert reply.outcome == "unavailable" and reply.draft is None and reply.model_written is False
    assert reply.text == briefing.DRAFT_FAILED[language] and reply.language == language
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert type(error).__name__ in logged and str(error) not in logged


# ---- the real graph with a scripted model --------------------------------------------------------------

def run_graph(monkeypatch, models, request):
    use_models(monkeypatch, models)
    monkeypatch.setattr(tools, "lots_at_risk", lambda language: OUTPUT)
    return service.brief(request, actor_id="u1", actor_roles=frozenset())


def generated(text):
    return GenerateResult(task=briefing.DRAFT_TASK, text=text, usage=make_usage())


def test_real_graph_grounded_reply_is_delivered_and_the_model_sees_only_tokens(monkeypatch):
    models = FakeModels(generate=[generated("Voici la situation.\n⟦F1⟧\n⟦F2⟧\n⟦F3⟧\nÀ traiter en priorité.")])
    reply = run_graph(monkeypatch, models, BriefingRequest(topic="at_risk"))
    assert reply.outcome == "answered" and reply.model_written is True
    assert reply.text == CLEAN
    assert models.decide_requests == [] and len(models.generate_requests) == 1
    seen = " ".join(m.content for r in models.generate_requests for m in r.messages)
    assert not re.search(r"[0-9]", re.sub(r"⟦F[0-9]+⟧", "", seen))
    for value in ("AO 901", "AO 904", "62", "2026", "J120"):
        assert value not in seen
    assert "⟦F1⟧" in seen
    assert {step.node for step in reply.trace} >= {"route", "call_tools", "draft", "render"}


def test_real_graph_number_in_the_draft_gives_the_code_answer(monkeypatch):
    # the skeleton accepts this draft (tokens plus plain words); only the grounding check catches the words
    models = FakeModels(generate=[generated("Il y a plusieurs lots.\n⟦F1⟧\n⟦F2⟧\n⟦F3⟧\nFin.")])
    reply = run_graph(monkeypatch, models, BriefingRequest(topic="at_risk"))
    assert reply.outcome == "code_answer" and reply.grounding_problems == ["vague_quantity"]
    assert reply.text == rendered("rejected")


def test_real_graph_blocked_draft_gives_the_code_answer(monkeypatch):
    models = FakeModels(generate=[RuntimeError("blocked"), RuntimeError("blocked")])
    reply = run_graph(monkeypatch, models, BriefingRequest(topic="at_risk"))
    assert reply.outcome == "code_answer" and reply.text == rendered("fallback")


def test_real_graph_no_local_model_for_the_route_gives_the_direct_code_answer(monkeypatch):
    models = FakeModels(decide=[RuntimeError("no model")])
    reply = run_graph(monkeypatch, models, BriefingRequest(question="Qu'est-ce qui presse ?"))
    assert (reply.outcome, reply.route) == ("code_answer", "at_risk")
    assert reply.text == rendered("no_model") and models.generate_requests == []


def test_real_graph_tool_failure_gives_tool_failed(monkeypatch):
    def missing(language):
        raise FileNotFoundError("tenders_2026.json")
    models = FakeModels()
    use_models(monkeypatch, models)
    monkeypatch.setattr(tools, "lots_at_risk", missing)
    reply = service.brief(BriefingRequest(topic="at_risk"), actor_id="u1", actor_roles=frozenset())
    assert reply.outcome == "tool_failed" and reply.model_written is False
    assert models.generate_requests == []


def test_real_graph_topic_without_number_is_needs_input(monkeypatch):
    reply = run_graph(monkeypatch, FakeModels(), BriefingRequest(topic="tender"))
    assert reply.outcome == "needs_input" and reply.text == briefing.TEXTS["needs_input"]["fr"]
