"""The legal assistant through the real inference runtime, gate and registry, with a scripted in-process model.

No network, no real model. The legal corpus is the fictitious fixtures of proc_legal; the rule catalogue is the
real one. The scripted model only ever answers a choice (an option letter): the order of the options is the
catalogue order of the applicable notes, `aucune` last. Every amount and date is invented.
"""
import json
import re
from datetime import date
from pathlib import Path

import pytest
from langchain_core import globals as lc_globals
from langchain_core.tracers import context as tracer_context

from kernel.config import InferenceSettings, Settings
from modules.agent.contract import TRACING_ENV_VARS
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, http_model, write_registry
from modules.proc_legal_assistant import contract as assistant
from modules.proc_legal import contract as legal
from modules.proc_legal import service as legal_service

FIXTURES = Path(legal.__file__).parent / "tests" / "fixtures"
LOADED = ("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml", "fictif_decret_v2_fr.yaml")
AS_OF = date(2026, 6, 1)  # after the effective date of v2 (2020-01-01)
DECISION_INSTRUCTION = "Choose exactly one of the following options."
OPTION_LINE = re.compile(r"^\[[A-Z]\] (.*)$")
AMOUNT_DIGITS = ("351", "820")  # the amount 351 820 in the questions below
QUESTION_FR = "Quelle procédure pour des travaux d'un montant de 351 820 DT TTC ?"
QUESTION_AR = "ما هي المسطرة لأشغال بمبلغ 351 820 د.ت بكل الأداءات؟"
# the candidates of this question, in catalogue order: confirm_rules A, estimate_basis B, nature_check C,
# committee_open D, fictitious E, aucune F; after a pick the remaining ones are lettered again
FIRST_ROUND_CONFIRM = "reply:A"
SECOND_ROUND_NONE = "reply:E"
WORDS = {  # what the spec says each sentence holds, written here and not read from the module
    "fr": {"simplified": "procédure simplifiée", "unconfirmed": "Règle non confirmée", "to_confirm": "à confirmer",
           "confirm_rules": "Les règles marquées « à confirmer » doivent être vérifiées dans le texte consolidé "
                            "avant toute décision.", "term": "Quelle procédure"},
    "ar": {"simplified": "المسطرة المبسطة", "unconfirmed": "قاعدة غير مؤكدة", "to_confirm": "تحتاج إلى تأكيد",
           "confirm_rules": "يجب التحقق من القواعد المشار إليها بعبارة «تحتاج إلى تأكيد» في النص المدمج قبل أي قرار.",
           "term": "المسطرة"},
}
REVIEWER_EXAMPLES = (
    "Le délai est d'un mois",
    "Optez pour le négocié",
    "La commission d'ouverture est la commission des marchés",
    "Le montant est de 12 000 DT",
    "Selon l'article 77, la procédure est l'appel d'offres",
    "Aucun risque d'expiration",
)


class RecordingAdapter(FakeAdapter):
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


@pytest.fixture(autouse=True)
def fictitious_corpus():
    legal_service._reset_memory()
    for name in LOADED:
        source, preamble = legal.load_source_file(FIXTURES / name)
        legal.import_source(source, preamble)
    yield
    legal_service._reset_memory()


@pytest.fixture
def harness(tmp_path):
    runtimes = []

    def build(models, script=None, adapters=None):
        route, bind, draft = ("proc.legal_assistant_route", "proc.legal_assistant_bind", "proc.legal_assistant_draft")
        main = models[0]["id"]
        tasks = [{"task": route, "operation": "decide", "priority": "live", "model": main},
                 {"task": bind, "operation": "decide", "priority": "live", "model": main},
                 {"task": draft, "operation": "generate", "priority": "live", "model": main}]
        path = write_registry(tmp_path, models, tasks)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
            live_backoff_s=0.01, background_backoff_s=0.01))
        adapter, sink = RecordingAdapter(script), MemorySink()
        rt = build_runtime(settings, adapters=adapters or {"fake": adapter},
                           meter=AsyncMeter(sink, flush_interval_s=0.05))
        rt.test_adapter, rt.test_sink = adapter, sink
        runtimes.append(rt)
        return rt

    yield build
    for rt in runtimes:
        shutdown(rt, timeout_s=0.5)


def scripted(harness, *entries):
    return harness([fake_model("fake.local", decide_mode="verbalized", clearance="confidential")],
                   {"fake.local": list(entries)})


def ask(rt, question=QUESTION_FR, *, can_read_risk=True, **request):
    with use_runtime(rt):
        return assistant.ask(assistant.AskRequest(question=question, **request), can_read_risk=can_read_risk,
                             as_of=AS_OF)


def sent_messages(rt) -> list[str]:
    return [text for call in rt.test_adapter.sent for text in call]


def by_kind(answer, kind):
    return [s for s in answer.sentences if s.kind == kind]


def assert_confidential_only(rt, expected_calls: int | None = None):
    """Every metered call is at level confidential, on the local model, on the assistant's own tasks, by decide.

    A failed attempt is metered with a closing `no_model` row that names no model; a clean run has no such row."""
    rt.meter.flush(2.0)
    rows = rt.test_sink.rows
    assert rows
    assert {r.data_level for r in rows} == {"confidential"}
    assert {r.model for r in rows} <= {"fake.local", None}
    assert {r.task for r in rows} <= {"proc.legal_assistant_route", "proc.legal_assistant_bind", "proc.legal_assistant_draft"}
    assert {r.operation for r in rows} == {"decide"}  # no generate call: no model-written text exists
    if expected_calls is not None:
        assert len(rt.test_adapter.sent) == expected_calls
        assert [r.outcome for r in rows] == ["ok"] * expected_calls


@pytest.mark.parametrize("language, question", [("fr", QUESTION_FR), ("ar", QUESTION_AR)])
def test_demo_works_question(harness, language, question):
    rt = scripted(harness, FIRST_ROUND_CONFIRM, SECOND_ROUND_NONE)
    answer = ask(rt, question, language=language)
    assert answer.outcome == "answered" and answer.language == language
    assert answer.sections == ["procedure"]
    procedure, = by_kind(answer, "procedure")
    assert (procedure.label, "to_confirm" in procedure.flags) == ("legal", True)
    assert procedure.rule_id == "article_50_thresholds"
    assert WORDS[language]["simplified"] in procedure.text
    assert WORDS[language]["unconfirmed"] in procedure.text
    committee, = by_kind(answer, "committee")
    assert committee.label == "legal" and "to_confirm" in committee.flags and committee.rule_id is None
    assert WORDS[language]["to_confirm"] in committee.text
    assert {c.rule_id for c in answer.citations} == {"article_50_thresholds", "simplified_commission_invitation"}
    invitation, = by_kind(answer, "invitation")
    assert invitation.label == "legal" and invitation.rule_id == "simplified_commission_invitation"
    citation_50 = next(c for c in answer.citations if c.article == "50")
    assert (citation_50.version, citation_50.version_basis) == ("v2", "corpus_unconfirmed")
    assert citation_50.fictitious is True and citation_50.text_id == "fictif-decret-achats"
    cited, = [s for s in by_kind(answer, "citation") if s.rule_id == "article_50_thresholds"]
    assert cited.label == "legal" and "50" in cited.text and "v2" in cited.text
    assert answer.fictitious_corpus is True
    conflict, = answer.conflicts
    assert conflict.kind == "citation_missing" and conflict.subject == "simplified_commission_invitation"
    assert "article 51" in conflict.source_a and "fictif-decret-achats" in conflict.source_b
    assert [n.id for n in answer.notes] == ["confirm_rules"]
    assert answer.notes[0].text == WORDS[language]["confirm_rules"]
    assert answer.notes_status == "selected"
    assert_confidential_only(rt, expected_calls=2)
    for digits in AMOUNT_DIGITS:
        assert digits not in "\n".join(sent_messages(rt))
    assert WORDS[language]["term"] in "\n".join(sent_messages(rt))  # the question itself did reach the local model


def test_model_output_is_only_a_choice(harness):
    baseline = ask(scripted(harness, "reply:F"))  # the model picks `aucune` at once
    assert baseline.notes == [] and baseline.notes_status == "none"
    for example in REVIEWER_EXAMPLES:
        rt = scripted(harness, example, example)
        answer = ask(rt)
        assert answer.notes == [] and answer.notes_status != "selected", example
        assert answer.sentences == baseline.sentences, example
        assert answer.citations == baseline.citations and answer.conflicts == baseline.conflicts, example
        assert example not in answer.model_dump_json(), example
        assert example not in json.dumps(answer.model_dump(mode="json"), ensure_ascii=False), example
        assert_confidential_only(rt)


def test_external_model_only_gives_facts_alone(harness):
    external = RecordingAdapter()
    rt = harness([http_model("ext.main", clearance="internal")], adapters={"lunaroute": external})
    answer = ask(rt)
    assert answer.outcome == "answered" and answer.notes == [] and answer.notes_status == "unavailable"
    assert by_kind(answer, "procedure") and by_kind(answer, "committee") and by_kind(answer, "citation")
    assert external.sent == [] and external.calls == []
    assert rt.test_adapter.sent == []


def test_unknown_nature_asks(harness):
    rt = scripted(harness)
    answer = ask(rt, "Quelle procédure pour un montant de 351 820 DT TTC ?")
    assert answer.outcome == "needs_input" and answer.reason == "nature_unknown"
    assert answer.prompt and not answer.sentences and not answer.notes
    assert rt.test_adapter.sent == []


def test_article_question(harness):
    rt = scripted(harness, "reply:A", "reply:A")
    answer = ask(rt, "Que dit l'article 50 ?")
    assert answer.sections == ["article"]
    article, = by_kind(answer, "article")
    assert article.label == "legal" and "50" in article.text and "v2" in article.text
    citation, = answer.citations
    assert (citation.article, citation.version, citation.fictitious) == ("50", "v2", True)
    source, preamble = legal.load_source_file(FIXTURES / "fictif_decret_v2_fr.yaml")
    full = next(a.text for a in source.articles if a.key == "50")
    assert citation.excerpt and full.startswith(citation.excerpt)
    assert_confidential_only(rt)


def test_tender_reference_in_question(harness):
    rt = scripted(harness, "reply:A", "reply:A")
    answer = ask(rt, "Où en est le marché 106 ?")
    assert answer.outcome == "answered" and answer.sections == ["tender"]
    j120, = by_kind(answer, "tender_j120")
    assert j120.label == "contractual" and j120.rule_id == "offer_validity_j120"
    legal_end, = by_kind(answer, "tender_legal_end")
    assert legal_end.label == "legal" and "to_confirm" in legal_end.flags
    assert WORDS["fr"]["to_confirm"] in legal_end.text
    assert not any(c.kind == "offer_validity" for c in answer.conflicts)
    assert_confidential_only(rt)
