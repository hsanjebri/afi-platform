"""The same question in French, Arabic, Tunisian (Arabic script and arabizi) and English, through both assistants.

The briefing's model only chooses the route (a scripted letter): these tests prove the code around it, so the five
languages reach the same route with the same facts. The legal assistant's answers are compared without the source
language of a citation, which legitimately differs. A leak scan walks every user-facing field of the English replies
and looks for any fixed French string of the code-written tables. Every tender, alert and amount here is invented.
"""
import re
from collections import Counter

import pytest

from kernel.config import InferenceSettings, Settings
from modules.agent import prompts as agent_prompts
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry
from modules.proc_assistant import briefing, code_answer, labels, memory, service, tools
from modules.proc_assistant.contract import BriefingReply, BriefingRequest, DraftRef
from modules.proc_drafts import contract as drafts
from modules.proc_legal_assistant import contract as assistant
from modules.proc_assistant import tools as assistant_tools
from modules.proc_legal_assistant import facts as legal_facts
from modules.proc_legal_assistant import notes as legal_notes
from modules.proc_legal_assistant import texts as legal_texts
from modules.proc_or import contract as or_contract
from modules.proc_or import save as or_save
from modules.proc_or.contract import SaveResult

from modules.proc_assistant.tests.test_tools_english import FRENCH_TOOL_FRAGMENTS

# fixtures and helpers of the two existing end-to-end suites (the legal harness is redefined below: one registry
# holds the tasks of both assistants)
from app.tests.test_briefing_end_to_end import (  # noqa: F401  (fixtures are used by name)
    ROUTE_LETTER, RecordingAdapter, clean_tracing, external_runtime, risk_of, stored_alert, world,
)
from app.tests.test_assistant_end_to_end import (  # noqa: F401
    AS_OF, FIRST_ROUND_CONFIRM, SECOND_ROUND_NONE, fictitious_corpus,
)

BRIEFING_TASKS = ("proc.briefing_route", "proc.briefing_bind", "proc.briefing_draft")
LEGAL_TASKS = ("proc.legal_assistant_route", "proc.legal_assistant_bind", "proc.legal_assistant_draft")
OPERATIONS = ("decide", "decide", "generate")


@pytest.fixture
def harness(tmp_path):
    runtimes = []

    def build(models, script=None, adapters=None):
        main = models[0]["id"]
        tasks = [{"task": task, "operation": op, "priority": "live", "model": main}
                 for task, op in zip(BRIEFING_TASKS + LEGAL_TASKS, OPERATIONS + OPERATIONS)]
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
    return harness([fake_model("fake.main", clearance="confidential", decide_mode="verbalized")],
                   {"fake.main": list(entries)})


@pytest.fixture
def agent_replies(monkeypatch):
    """Every AgentReply of the briefing agent, in order (the facts and tool calls are not on the BriefingReply)."""
    seen = []
    real = service.agent.run

    def run(spec, request):
        reply = real(spec, request)
        seen.append(reply)
        return reply

    monkeypatch.setattr(service.agent, "run", run)
    return seen


# ---- the briefing: one route, the same facts, in five languages -----------------------------------------------
GRAPH_LANGUAGE = {"fr": "fr", "ar": "ar", "aeb": "ar", "en": "en"}
WORDS = {"fr": "Voici la situation.", "ar": "Voici la situation.", "aeb": "Voici la situation.",
         "en": "Here is the situation."}
TAIL = {"fr": "À traiter en priorité.", "ar": "À traiter en priorité.", "aeb": "À traiter en priorité.",
        "en": "To be handled with priority."}
# (question, expected reply language); the router is scripted to one letter, the languages are detected by code
BRIEFING_QUESTIONS = {
    "at_risk": [
        ("Quels marchés sont à risque ?", "fr"),
        ("ما هي الأقساط المعرضة للخطر ؟", "ar"),
        ("شنوة الصفقات اللي فيها خطر برشا ؟", "aeb"),
        ("chnowa el marchés elli fihom khatar barcha ?", "aeb"),
        ("Which tenders are at risk?", "en"),
    ],
    "tender": [
        ("Où en est l'AO 12 ?", "fr"),
        ("أين وصلت الصفقة 12 ؟", "ar"),
        ("شنوة صار في الصفقة 12 برشا ؟", "aeb"),
        ("chnowa wadhiyet el safka 12 barcha ?", "aeb"),
        ("What is the status of tender 12?", "en"),
    ],
}
USER_NUMBERS = {"at_risk": 0, "tender": 1}
TOOL_OF = {"at_risk": lambda lang: tools.lots_at_risk(language=lang),
           "tender": lambda lang: tools.tender_status(tender=12, language=lang)}


def draft_of(output, language, user_numbers=0):
    """A draft that places every tool token; the numbers of the question take the first tokens."""
    tokens = "\n".join(f"⟦F{i}⟧" for i in range(1 + user_numbers, len(output.items) + 2 + user_numbers))
    return f"reply:{WORDS[language]}\n{tokens}\n{TAIL[language]}"


def ask_briefing(rt, question, roles=("director_general",), **request):
    with use_runtime(rt):
        return service.brief(BriefingRequest(question=question, **request), actor_id="u-e2e",
                             actor_roles=frozenset(roles))


def english_briefing(harness, question, route, output=None, user_numbers=0):
    """One English briefing reply with a scripted route and, when the route drafts, a draft over `output`."""
    entries = [f"reply:{ROUTE_LETTER[route]}"]
    if output is not None:
        entries.append(draft_of(output, "en", user_numbers))
    return ask_briefing(scripted(harness, *entries), question)


@pytest.mark.parametrize("route", ["at_risk", "tender"])
def test_briefing_same_route_same_facts(harness, world, agent_replies, route):
    """The model chooses the route; this proves the code around it: language, tool arguments and facts."""
    world.risks.append(risk_of(12, 0.4))
    runs = []
    for question, expected in BRIEFING_QUESTIONS[route]:
        rt = scripted(harness, f"reply:{ROUTE_LETTER[route]}", draft_of(TOOL_OF[route](GRAPH_LANGUAGE[expected]),
                                                                       expected, USER_NUMBERS[route]))
        before = len(agent_replies)
        reply = ask_briefing(rt, question)
        assert len(agent_replies) == before + 1, question
        agent = agent_replies[-1]
        facts = {f.token: f for f in agent.facts}
        bound = sorted((name, facts[token].display) for call in agent.tool_calls if call.ok
                       for name, token in call.arguments.items() if token != "context")
        tool_facts = [f for f in agent.facts if f.source == "tool"]
        runs.append({
            "language": reply.language, "route": reply.route, "outcome": reply.outcome, "bound": bound,
            "count": len(tool_facts), "digits": Counter(re.findall(r"\d+", " ".join(f.display for f in tool_facts))),
            "rt": rt,
        })
    assert [r["language"] for r in runs] == ["fr", "ar", "aeb", "aeb", "en"]
    for key in ("route", "bound", "count", "digits"):
        assert all(r[key] == runs[0][key] for r in runs), (key, [r[key] for r in runs])
    assert runs[0]["route"] == route and runs[0]["count"] >= 2 and runs[0]["digits"]
    assert all(r["outcome"] == "answered" for r in runs)
    if route == "tender":
        assert runs[0]["bound"] == [("tender", "12")]
    else:
        assert runs[0]["bound"] == []
    sent = [text for call in runs[-1]["rt"].test_adapter.sent for text in call]
    system = [text for text in sent if "Reply language: English." in text]
    assert system and briefing._PROMPT_EN.split(". ")[0] in system[0]
    for run in runs[:-1]:
        assert not any("Reply language: English." in text for call in run["rt"].test_adapter.sent for text in call)


# ---- the legal assistant: the same facts in four languages ----------------------------------------------------
ARTICLE = [  # (question, screen language, expected answer language)
    ("Que dit l'article 50 ?", "fr", "fr"),
    ("ماذا يقول الفصل 50 ؟", "ar", "ar"),
    ("شنوة يقول الفصل 50 ؟", "ar", "ar"),
    ("What does article 50 say?", "fr", "en"),
]
WORKS = [
    ("Quelle procédure pour des travaux d'un montant de 350 000 DT TTC ?", "fr", "fr"),
    ("ما هي المسطرة لأشغال بمبلغ 350 000 د.ت بكل الأداءات ؟", "ar", "ar"),
    ("What procedure applies to a 350,000 TND works contract?", "fr", "en"),
]


def legal(harness, question, screen, *entries):
    rt = scripted(harness, *entries)
    with use_runtime(rt):
        answer = assistant.ask(assistant.AskRequest(question=question, language=screen), can_read_risk=True,
                               as_of=AS_OF)
    return answer, rt


def comparable(answer):
    """What must not depend on the language of the question; `Citation.language` names the source text."""
    return {
        "sections": answer.sections,
        "citations": [(c.rule_id, c.text_id, c.article, c.version, c.version_basis) for c in answer.citations],
        "sentences": [(s.kind, s.label, tuple(s.flags), s.rule_id) for s in answer.sentences],
        "conflicts": [(c.kind, c.subject) for c in answer.conflicts],
        "notes": [(n.id, n.label) for n in answer.notes],
        "outcome": answer.outcome,
    }


@pytest.mark.parametrize("cases, entries", [(ARTICLE, ("reply:A", "reply:A")),
                                            (WORKS, (FIRST_ROUND_CONFIRM, SECOND_ROUND_NONE))],
                         ids=["article_50", "works_350000"])
def test_legal_same_facts(harness, cases, entries):
    answers = [legal(harness, question, screen, *entries)[0] for question, screen, _ in cases]
    assert [a.language for a in answers] == [expected for _, _, expected in cases]
    first = comparable(answers[0])
    assert first["citations"] and first["sentences"]
    for answer in answers[1:]:
        assert comparable(answer) == first
    assert all(a.outcome == "answered" for a in answers)
    # the source language is the one thing allowed to differ: it is a Citation field, so it is simply not compared
    assert all(c.language in ("fr", "ar") for a in answers for c in a.citations)


# ---- the Done-when questions in English -----------------------------------------------------------------------
def test_done_when_questions_in_english(harness, world):
    risk = english_briefing(harness, "Which tenders are at risk?", "at_risk", tools.lots_at_risk(language="en"))
    assert (risk.language, risk.route, risk.outcome) == ("en", "at_risk", "answered")
    assert "(simulated)" in risk.text and "J120 on" in risk.text

    procedure, _ = legal(harness, "What procedure applies to a 350,000 TND works contract?", "fr",
                         FIRST_ROUND_CONFIRM, SECOND_ROUND_NONE)
    assert (procedure.language, procedure.outcome, procedure.sections) == ("en", "answered", ["procedure"])
    cited, = [s for s in procedure.sentences if s.kind == "citation" and s.rule_id == "article_50_thresholds"]
    assert "Article 50" in cited.text and "version v2" in cited.text and cited.label == "legal"
    citation = next(c for c in procedure.citations if c.article == "50")
    assert (citation.version, citation.version_basis) == ("v2", "corpus_unconfirmed")
    assert "simplified procedure" in next(s.text for s in procedure.sentences if s.kind == "procedure")

    article, _ = legal(harness, "What does article 50 say?", "fr", "reply:A", "reply:A")
    assert (article.language, article.outcome, article.sections) == ("en", "answered", ["article"])
    sentence, = [s for s in article.sentences if s.kind == "article"]
    assert "Article 50" in sentence.text and "version v2" in sentence.text and sentence.label == "legal"
    citation, = article.citations
    assert (citation.article, citation.version) == ("50", "v2")


def test_no_amount_english_procedure_question_behaves_like_the_french_one(harness):
    french, french_rt = legal(harness, "Quelle procédure pour des travaux ?", "fr")
    english, english_rt = legal(harness, "What procedure applies to a works contract?", "fr")
    assert (french.language, english.language) == ("fr", "en")
    assert comparable(english) == comparable(french)
    assert english.sections == ["search"] and not english.citations  # no amount: no procedure is computed
    assert [s.kind for s in english.sentences] == ["search_empty"]
    assert english.sentences[0].text != french.sentences[0].text
    assert len(english_rt.test_adapter.sent) == len(french_rt.test_adapter.sent)  # the same model calls


# ---- the French alternatives of proc_or are the French of the label table -------------------------------------
def test_french_alternatives_match_proc_or():
    assert len(or_save.ALTERNATIVES) == len(or_save.ALTERNATIVE_KEYS) == len(labels.ALTERNATIVE)
    for i, key in enumerate(or_save.ALTERNATIVE_KEYS):
        assert labels.ALTERNATIVE[key]["fr"] == or_save.ALTERNATIVES[i]


# ---- no French fixed string in an English reply ---------------------------------------------------------------
MIN_FRAGMENT = 6
BRIEFING_MACHINE = frozenset({"outcome", "route", "language", "model_written", "conversation_id",
                              "grounding_problems", "draft.id", "draft.kind", "draft.status", "trace"})
LEGAL_MACHINE = frozenset({
    "outcome", "reason", "language", "sections", "sentences.kind", "sentences.label", "sentences.flags",
    "sentences.rule_id", "citations.rule_id", "citations.text_id", "citations.article", "citations.version",
    "citations.version_basis", "citations.effective_date", "citations.label", "citations.rule_status",
    "citations.fictitious", "citations.language",
    "citations.title", "citations.excerpt",  # the source text, quoted in its own language
    "conflicts.kind", "conflicts.subject", "conflicts.source_a", "conflicts.source_b",  # the raw flag
    "notes.id", "notes.label", "notes_status", "fictitious_corpus", "conversation_id", "level"})


def _pairs(obj):
    """(French, English) of every code-written text table: `{lang: text}` or a mapping of such entries."""
    if isinstance(obj, dict):
        if isinstance(obj.get("fr"), str):
            yield obj["fr"], obj.get("en", "")
        else:
            for value in obj.values():
                yield from _pairs(value)


def _tables():
    tables = [briefing.TEXTS, briefing.REMINDER_HELP, briefing.DRAFT_FAILED, briefing.OUT_OF_SCOPE, code_answer.TEXTS,
              memory.NUMBER_UNCLEAR, agent_prompts.DEFAULT_TEXTS, legal_texts.TEXTS, legal_notes.NONE_TEXT, legal_facts.TEXTS, assistant_tools.RECOMMENDATION,
              *(note.text for note in legal_notes.NOTES)]
    tables += [v for name, v in vars(labels).items() if isinstance(v, dict) and not name.startswith("_")
               and name != "ALTERNATIVE_UNKEYED"]
    return tables


# a French piece that is also an English word: the key's own English may keep it (the pieces of every other
# key are still scanned, and the key's own English is checked against its French by test_english_catalogues)
SHARED_WITH_ENGLISH = frozenset({"Article", "version", "signature", "services", "optimal"})


def french_fragments() -> set[str]:
    out = set(FRENCH_TOOL_FRAGMENTS) | {s.strip() for s in or_save.ALTERNATIVES}
    for table in _tables():
        for fr, _ in _pairs(table):
            for piece in re.split(r"\{[^}]*\}", fr):
                piece = piece.strip()
                if len(piece) >= MIN_FRAGMENT and piece.strip(" ,.;:()") not in SHARED_WITH_ENGLISH:
                    out.add(piece)
    return {f for f in out if len(f) >= MIN_FRAGMENT or f in FRENCH_TOOL_FRAGMENTS}


def strings_of(value, path=""):
    """Every (path, string) of a dumped reply; list indices are not part of the path."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from strings_of(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for item in value:
            yield from strings_of(item, path)


def scanned(reply, machine):
    """The strings the scan reads: every one except the explicitly excluded machine fields."""
    return [(p, s) for p, s in strings_of(reply.model_dump(mode="json"))
            if not any(p == m or p.startswith(m + ".") for m in machine)]


def leaks(reply, machine):
    fragments = french_fragments()
    return [(path, f) for path, text in scanned(reply, machine) for f in fragments if f in text]


def english_replies(harness, world, monkeypatch, stored_alert):
    """The English replies the scan covers, as (name, reply, machine-field list)."""
    world.risks.append(risk_of(12, 0.4))
    out = []

    def briefing_reply(name, question, route, output=None, user_numbers=0, **request):
        entries = [f"reply:{ROUTE_LETTER[route]}"] if route else []
        if output is not None:
            entries.append(draft_of(output, "en", user_numbers))
        reply = ask_briefing(scripted(harness, *entries), question, **request)
        out.append((name, reply, BRIEFING_MACHINE))
        return reply

    briefing_reply("at_risk", "Which tenders are at risk?", "at_risk", tools.lots_at_risk(language="en"))
    briefing_reply("tender", "What is the status of tender 12?", "tender", tools.tender_status(tender=12, language="en"), 1)
    cannot_save = SaveResult(lot_id="12", n=12, status="cannot_save", threshold=0.5, current_risk=0.8,
                             current_simulated=True, alternatives=list(or_save.ALTERNATIVES),
                             alternative_keys=list(or_save.ALTERNATIVE_KEYS))
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [cannot_save])
    saved = tools.save_tender_options(tender=12, language="en")
    assert any("Check with the legal adviser" in item.line for item in saved.items), saved
    briefing_reply("cannot_save", "How can tender 12 be saved?", "save_tender", saved, 1)
    briefing_reply("needs_input", "And for that same tender?", None)
    briefing_reply("out_of_scope", "What is the weather like today?", "out_of_scope")
    briefing_reply("reminder_help", "Prepare a reminder for the alert.", "reminder_help")
    rt, _ = external_runtime(harness)
    out.append(("no_model", ask_briefing(rt, "Which tenders are at risk?"), BRIEFING_MACHINE))
    drafts.reset_memory_store_for_tests()
    with use_runtime(scripted(harness)):
        reminder = service.brief(BriefingRequest(reminder_alert_id=stored_alert, language="en"), actor_id="u-e2e",
                                 actor_roles=frozenset({"director_general"}))
    out.append(("reminder", reminder, BRIEFING_MACHINE))

    for name, question, entries in (
            ("procedure", "What procedure applies to a 350,000 TND works contract?", (FIRST_ROUND_CONFIRM, SECOND_ROUND_NONE)),
            ("article", "What does article 50 say?", ("reply:A", "reply:A")),
            ("missing_article", "What does article 999 say?", ("reply:A",)),
            ("needs_nature", "What procedure applies to an amount of 350,000 TND?", ()),
            ("no_amount", "What procedure applies to a works contract?", ())):
        answer, _ = legal(harness, question, "fr", *entries)
        out.append((name, answer, LEGAL_MACHINE))
    return out


def test_no_french_fixed_string_in_english_replies(harness, world, monkeypatch, stored_alert):
    replies = english_replies(harness, world, monkeypatch, stored_alert)
    by_name = {name: reply for name, reply, _ in replies}
    assert all(r.language == "en" for r in by_name.values()), {n: r.language for n, r in by_name.items()}
    # the replies are the ones the list names, not an error text that happens to be English
    assert (by_name["at_risk"].outcome, by_name["at_risk"].route) == ("answered", "at_risk")
    assert (by_name["tender"].outcome, by_name["tender"].route) == ("answered", "tender")
    assert (by_name["cannot_save"].route, "legal adviser" in by_name["cannot_save"].text) == ("save_tender", True)
    assert by_name["needs_input"].outcome == "needs_input"
    assert by_name["out_of_scope"].text == briefing.OUT_OF_SCOPE["en"]
    assert by_name["reminder_help"].text == briefing.REMINDER_HELP["en"]
    assert by_name["no_model"].text.startswith(code_answer.TEXTS["no_model"]["en"])
    assert by_name["reminder"].draft.label == labels.DRAFT_LABEL["en"]
    assert by_name["procedure"].notes and by_name["procedure"].conflicts and by_name["procedure"].remarks
    assert by_name["article"].citations and by_name["missing_article"].sentences
    assert by_name["needs_nature"].reason == "nature_unknown" and by_name["needs_nature"].prompt
    assert by_name["no_amount"].sections == ["search"]  # no amount: a search, as in French
    seen = set()
    for name, reply, machine in replies:
        seen |= {p for p, _ in scanned(reply, machine)}
        assert leaks(reply, machine) == [], name
    assert {"text", "draft.label", "sentences.text", "notes.text", "remarks", "prompt", "conflicts.caption"} <= seen


def test_the_scan_bites_on_every_reply_field(harness, world, monkeypatch):
    """A French fixed string in an English table or in any scanned field is found; an excluded field is not."""
    fragments = french_fragments()
    assert "projet à valider" in fragments and "procédure simplifiée" in fragments
    assert any(f.startswith("Voici la réponse établie") for f in fragments)
    monkeypatch.setitem(briefing.OUT_OF_SCOPE, "en", briefing.OUT_OF_SCOPE["fr"])
    reply = english_briefing(harness, "What is the weather like today?", "out_of_scope")
    assert reply.language == "en" and leaks(reply, BRIEFING_MACHINE)
    draft_reply = BriefingReply(text="Ready.", outcome="draft_prepared", language="en", route=None,
                                model_written=False, draft=DraftRef(id=1, kind="reminder", status="pending",
                                                                    label=labels.DRAFT_LABEL["fr"]))
    assert ("draft.label", labels.DRAFT_LABEL["fr"]) in [(p, s) for p, s in scanned(draft_reply, BRIEFING_MACHINE)]
    assert any(p == "draft.label" for p, _ in leaks(draft_reply, BRIEFING_MACHINE))


def test_a_keys_own_french_copied_into_its_english_is_found(harness, monkeypatch):
    """The fragments come from the French side only: a key whose English is its own French is not forgiven."""
    monkeypatch.setitem(briefing.OUT_OF_SCOPE, "en", briefing.OUT_OF_SCOPE["fr"])
    fragments = french_fragments()
    assert any(f in briefing.OUT_OF_SCOPE["fr"] for f in fragments if len(f) >= 20)
    reply = english_briefing(harness, "What is the weather like today?", "out_of_scope")
    assert reply.text == briefing.OUT_OF_SCOPE["fr"] and leaks(reply, BRIEFING_MACHINE)


def test_a_new_text_field_is_scanned_by_default():
    from pydantic import BaseModel

    class Reply(BaseModel):
        outcome: str = "answered"
        brand_new_field: str = "Les règles marquées « à confirmer » doivent être vérifiées"

    assert leaks(Reply(), BRIEFING_MACHINE) and leaks(Reply(), LEGAL_MACHINE)
    assert leaks(Reply(brand_new_field="Plain English."), BRIEFING_MACHINE) == []
