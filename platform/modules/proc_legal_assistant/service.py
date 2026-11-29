"""The ask flow: the question is parsed by code, sections and facts are written by code, the model only picks notes."""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from kernel.health import ModuleHealth, stub_health
from modules.agent.contract import run
from modules.proc_legal_assistant import facts as facts_module
from modules.proc_legal_assistant import memory
from modules.proc_legal_assistant import notes as notes_module
from modules.proc_legal_assistant.intent import is_preparation_request
from modules.proc_legal_assistant.languages import confident_language, reply_language
from modules.proc_legal_assistant.models import (
    AnswerConflict, AskRequest, AssistantAnswer, Nature, ProcedureAnswer, Section, SelectedNote,
)
from modules.proc_legal_assistant.nature import NatureResult, category_of, resolve
from modules.proc_legal_assistant.parsing import Parsed, TargetRef, parse
from modules.proc_legal_assistant.ports import Ports, default_ports
from modules.proc_legal_assistant.targets import Target, TargetProblem, resolve_target
from modules.proc_legal_assistant.texts import text

DEFAULT_RUNNER = run  # looked up at call time, so tests can patch it
TIMEZONE = "Africa/Tunis"


def health(db_schema: str) -> ModuleHealth:
    return stub_health("proc_legal_assistant", db_schema, ["ask"])


def _today() -> date:
    return datetime.now(ZoneInfo(TIMEZONE)).date()


def _needs(lang: str, reason: str, **fields: object) -> AssistantAnswer:
    """A question back to the person: no fact, no model call."""
    return AssistantAnswer(outcome="needs_input", reason=reason, language=lang,
                           prompt=text(f"needs_{reason}", lang, **fields))


def ask(request: AskRequest, *, can_read_risk: bool, as_of: date | None = None, ports: Ports | None = None,
        runner=None, owner_id: str | None = None) -> AssistantAnswer:
    """Answer one question from code-owned facts; read only. Unknown nature or target means asking.

    `owner_id` (the signed-in user) turns conversation memory on; `None` means no memory and no conversation id."""
    ports = ports or default_ports()
    detected = confident_language(request.question)
    english = detected == "en"
    parsed = parse(request.question, ports.normalize_article_key, english_amounts=english,
                   amounts_unsure=detected not in ("en", "fr", "ar", "aeb"))
    turn = memory.open_turn(request, parsed, owner_id, english)
    lang = reply_language(turn.language, detected, request.language)
    preparing = is_preparation_request(request.question)
    if turn.ask_reason:
        return _hinted(turn.close(_needs(lang, turn.ask_reason)), preparing)
    answer = _answer(request, lang, turn.parsed, turn.remembered_nature, turn.required_procedure,
                     can_read_risk=can_read_risk, as_of=as_of, ports=ports, runner=runner, english=english,
                     preparing=preparing)
    return _hinted(turn.close(answer), preparing)


def _hinted(answer: AssistantAnswer, preparing: bool) -> AssistantAnswer:
    """The read-only hint that the guided preparation exists; nothing else about the answer changes."""
    return answer.model_copy(update={"suggest": "preparation"}) if preparing else answer


def _answer(request: AskRequest, lang: str, parsed: Parsed, remembered_nature: NatureResult | None, required_procedure: bool, *,
            can_read_risk: bool, as_of: date | None, ports: Ports, runner, english: bool,
            preparing: bool = False) -> AssistantAnswer:
    today = as_of or _today()
    if parsed.amount_problem:
        return _needs(lang, parsed.amount_problem)

    screen = TargetRef(tender=request.tender, lot=request.lot) if request.tender or request.lot else None
    target = resolve_target(parsed.targets, screen, ports.get_tender)
    if isinstance(target, TargetProblem):
        return _needs(lang, target.reason, **({"reference": target.ref} if target.reason == "target_unknown" else {}))
    tender_target: Target | None = target

    if required_procedure and parsed.amount is None:
        return _needs(lang, "amount_missing")
    if preparing and parsed.amount is None and tender_target is None and not parsed.articles:
        # a purchase to prepare: the nature, then the estimate, are asked before anything is searched
        return _needs(lang, "amount_missing" if resolve(request.question, english=english).nature else "nature_unknown")

    nature = resolve(request.question, tender_target.lot.kind if tender_target else None, english=english)
    if remembered_nature is not None and tender_target is None and nature.nature is None:
        nature = remembered_nature
    if parsed.amount is not None:
        if nature.nature is None:
            return _needs(lang, "nature_unknown")
        if nature.category is None:
            return _needs(lang, "category_unknown")

    sections: list[Section] = []
    if tender_target:
        sections.append("tender")
    if parsed.articles:
        sections.append("article")
    if parsed.amount is not None:
        sections.append("procedure")
    if not sections:
        sections.append("search")

    facts = facts_module.Facts()
    if tender_target:
        facts.extend(facts_module.tender_facts(tender_target, can_read_risk=can_read_risk, lang=lang, as_of=today,
                                               ports=ports))
    for key in parsed.articles:
        facts.extend(facts_module.article_facts(key, lang=lang, as_of=today, ports=ports))
    if parsed.amount is not None:
        facts.extend(facts_module.procedure_facts(parsed.amount, nature, lang=lang, as_of=today, ports=ports))
    if "search" in sections:
        facts.extend(facts_module.search_facts(request.question, lang=lang, ports=ports))

    context = notes_module.NoteContext(
        sections=frozenset(sections), flags=facts.flags, committee_undetermined=facts.committee_undetermined,
        fictitious_corpus=facts.fictitious_corpus, risk_shown=facts.risk_shown, boundary=facts.boundary)
    try:
        selection = notes_module.select_notes(request.question, notes_module.candidates(context), lang,
                                              runner or DEFAULT_RUNNER)
        selected = [SelectedNote(id=i, label=notes_module.BY_ID[i].label, text=notes_module.BY_ID[i].text[lang])
                    for i in selection.ids]
        status = selection.status
    except Exception:
        selected, status = [], "unavailable"

    remarks = list(facts.remarks)
    if status == "unavailable":
        remarks.append(text("remark_notes_unavailable", lang))
    if nature.source == "conversation" and parsed.amount is not None:
        remarks.append(text("remark_nature_from_conversation", lang))
    remarks.append(text("remark_humans_decide", lang))
    return AssistantAnswer(
        outcome="answered", language=lang, sections=sections, sentences=facts.sentences, citations=facts.citations,
        conflicts=[AnswerConflict(**c.model_dump(), caption=facts_module.caption(c, lang)) for c in facts.conflicts], notes=selected, notes_status=status, remarks=remarks,
        fictitious_corpus=facts.fictitious_corpus)


def procedure_answer(amount: Decimal, nature: Nature, it: bool | None, *, lang: str, as_of: date,
                     ports: Ports | None = None) -> ProcedureAnswer:
    """Procedure and committee for an amount including tax: the sentences of `ask`, plus the catalogue's outcome.

    Raises ValueError when the category is unknown (supplies and studies need the IT marker)."""
    ports = ports or default_ports()
    category = category_of(nature, it)
    if category is None:
        raise ValueError("the category must be known before the procedure is asked")
    facts = facts_module.procedure_facts(amount, NatureResult(nature=nature, category=category, source="question"),
                                         lang=lang, as_of=as_of, ports=ports)
    result = ports.select_procedure(category, amount)
    outcome = result.details.get("outcome")
    committee = None
    if not facts.committee_undetermined:
        committee = str(ports.route_committee(ports.committee_case(facts_module.COMMITTEE_STAGE, category, amount)).value)
    return ProcedureAnswer(
        sentences=facts.sentences, citations=facts.citations,
        procedure_outcome=outcome if outcome in ("procedure", "to_confirm_by_person") else "undetermined",
        procedure=str(result.value) if outcome == "procedure" else None, committee=committee,
        committee_undetermined=facts.committee_undetermined, boundary=facts.boundary)
