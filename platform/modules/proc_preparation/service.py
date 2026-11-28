"""Guided tender preparation. `prepare` is a pure read: it merges the answer of the turn, then either asks the next
missing item or builds the prepared answer from the contracts of the other modules. The estimated amount is
confidential: it travels in the input the client sends back, it is never stored here, logged or audited, and no model
is ever called."""
from datetime import date

from kernel.config import get_settings
from modules.proc_contracts import contract as contracts
from modules.proc_legal_assistant import contract as legal
from modules.proc_preparation import sequence, steps
from modules.proc_preparation.models import (
    DocumentItem, Missing, PreparationAnswer, PreparationInput, PreparationSentence, Problem,
)
from modules.proc_preparation.texts import doc_title, skipped_text, t
from modules.proc_rules import contract as rules


def _extract(req: PreparationInput) -> tuple[PreparationInput, Problem | None]:
    """Fill what is still empty from the first sentence; a value already in the input always wins."""
    english = req.language == "en"
    changes: dict = {}
    if req.nature is None:
        changes["nature"] = legal.detect_nature(req.question, english=english)
    if req.it is None:
        changes["it"] = legal.detect_it(req.question)
    if req.quantity is None:
        changes["quantity"] = legal.read_quantity(req.question)
    problem: Problem | None = None
    if req.estimated_ttc is None:
        amount, found = legal.read_amount(req.question, english=english)
        if amount is not None and amount > 0:
            changes["estimated_ttc"] = amount
        elif found is not None:
            problem = found
    return req.model_copy(update={k: v for k, v in changes.items() if v is not None}), problem


def _ask(state: PreparationInput, item: Missing, problem: Problem | None) -> PreparationAnswer:
    clean = state.model_copy(update={"answering": None, "answer": None})
    return PreparationAnswer(outcome="needs_input", state=clean, question=sequence.question_for(item, clean, problem))


def _sentence(kind, text: str, label, *, flags=None, rule_id=None) -> PreparationSentence:
    return PreparationSentence(kind=kind, text=text, label=label, flags=flags or [], rule_id=rule_id)


def _plan_sentences(state: PreparationInput, check) -> list[PreparationSentence]:
    lang = state.language
    flags = ["to_confirm"] if check.status in ("plan_not_loaded", "to_decide") else []
    if check.status == "found":
        text = t("s_plan_found", lang, plan_n=check.plan_n, plan_label=check.plan_label)
    elif check.status == "not_found":
        text = t("s_plan_not_found", lang)
    elif check.status == "to_decide":
        text = t("s_plan_to_decide", lang)
    else:
        text = t("s_plan_not_loaded", lang)
    out = [_sentence("plan_check", text, "internal", flags=flags)]
    if (state.in_plan is True and check.status == "not_found") or (state.in_plan is False and check.status == "found"):
        declared = t("choice_yes" if state.in_plan else "choice_no", lang)
        found = t("plan_found" if check.status == "found" else "plan_not_found", lang)
        out.append(_sentence("plan_check", t("s_plan_contradiction", lang, declared=declared, found=found), "internal",
                             flags=["to_confirm"]))
    return out


def _documents(nature: str, lang: str) -> list[DocumentItem]:
    return [DocumentItem(doc=d.doc, title=doc_title(d.doc, lang), article=d.article, version=d.version, label=d.kind,
                         flags=list(d.flags)) for d in rules.preparation_documents(nature)]


def prepare(req: PreparationInput, *, as_of: date | None = None) -> PreparationAnswer:
    """The next question, or the prepared answer once every item is given or skipped. Read only, no model."""
    today = as_of or get_settings().today()
    state, extraction_problem = _extract(req)
    answered = state.answering
    state, problem = sequence.apply_answer(state, today)
    asked: Missing | None = answered if problem else None
    if asked is None:  # a date the input carries itself may break a rule: clear it and ask it again
        violation = sequence.date_problem(state, today)
        if violation:
            item, problem = violation
            field = "delivery_by" if item == "delivery_date" else "planned_opening"
            state = state.model_copy(update={field: None})
            asked = item
    state = state.model_copy(update={"skipped": list(dict.fromkeys(
        s for s in state.skipped if not sequence.is_set(state, s)))})
    if asked is None:
        asked = sequence.next_missing(state)
        problem = extraction_problem if asked == "amount" else None
    if asked is not None:
        return _ask(state, asked, problem)
    return _prepared(state, today)


def _prepared(state: PreparationInput, today: date) -> PreparationAnswer:
    lang = state.language
    assert state.nature is not None and state.estimated_ttc is not None  # next_missing guarantees both
    answer = legal.procedure_answer(state.estimated_ttc, state.nature, state.it, lang=lang, as_of=today)
    sentences = [_sentence(s.kind, s.text, s.label, flags=list(s.flags), rule_id=s.rule_id) for s in answer.sentences]
    check = contracts.find_plan_line(state.question, state.nature, state.estimated_ttc)
    sentences += _plan_sentences(state, check)
    if state.skipped:
        sentences.append(_sentence("closing", skipped_text(list(state.skipped), lang), "recommendation"))
    sentences.append(_sentence("closing", t("s_closing_next", lang), "recommendation"))
    sentences.append(_sentence("closing", t("s_closing_human", lang), "recommendation"))
    clean = state.model_copy(update={"answering": None, "answer": None})
    return PreparationAnswer(
        outcome="prepared", state=clean, sentences=sentences, citations=answer.citations,
        procedure_outcome=answer.procedure_outcome, procedure=answer.procedure, committee=answer.committee,
        steps=steps.build_steps(state.planned_opening, answer.procedure), documents=_documents(state.nature, lang),
        plan_check=check)
