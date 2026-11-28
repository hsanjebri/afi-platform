"""Guided tender preparation. `prepare` is a pure read: it merges the answer of the turn, then either asks the next
missing item or builds the prepared answer from the contracts of the other modules. The estimated amount is
confidential: it travels in the input the client sends back, it is never stored here, logged or audited, and no model
is ever called. `create_checklist` is the one write, an explicit call that stores a pending draft « projet à valider »."""
import hashlib
from datetime import date
from decimal import Decimal

from kernel.config import get_settings
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import contract as drafts
from modules.proc_legal_assistant import contract as legal
from modules.proc_preparation import sequence, steps
from modules.proc_preparation.models import (
    DocumentItem, Missing, PreparationAnswer, PreparationInput, PreparationSentence, Problem,
)
from modules.proc_preparation.texts import doc_title, nature_name, skipped_text, t
from modules.proc_rules import contract as rules

CALCULATION = "preparation_checklist"
CALCULATION_VERSION = "1"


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


def checklist_target(req: PreparationInput, created_by: str, as_of: date) -> str:
    """One stable target per preparation, so the same preparation never makes a second draft."""
    key = "|".join([" ".join(req.question.lower().split()), str(req.nature), created_by, as_of.isoformat()])
    return "preparation:" + hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def create_checklist(req: PreparationInput, *, created_by: str, as_of: date | None = None) -> drafts.Draft:
    """Store the checklist draft of a complete preparation, in French, « projet à valider ».
    Raises ValueError("preparation_incomplete") unless every item is given or skipped. Nothing is sent or launched."""
    today = as_of or get_settings().today()
    answer = prepare(req.model_copy(update={"language": "fr"}), as_of=today)
    if answer.outcome != "prepared":
        raise ValueError("preparation_incomplete")
    s = answer.state
    assert s.nature is not None and s.estimated_ttc is not None
    category = legal.category_of(s.nature, s.it)
    fields = {
        "object": s.question, "nature": s.nature, "category": category,
        "estimated_ttc": format(s.estimated_ttc, "f"),  # the one place the estimate is kept
        "quantity": s.quantity, "lots": s.lots,
        "delivery_by": s.delivery_by.isoformat() if s.delivery_by else None,
        "planned_opening": s.planned_opening.isoformat() if s.planned_opening else None,
        "budget_line": s.budget_line, "in_plan_declared": s.in_plan,
        "plan_check": answer.plan_check.model_dump(mode="json") if answer.plan_check else None,
        "procedure": answer.procedure, "committee": answer.committee,
        "steps": [x.model_dump(mode="json") for x in answer.steps],
        "documents": [x.model_dump(mode="json") for x in answer.documents],
        "citations": [c.model_dump(mode="json", exclude={"excerpt"}) for c in answer.citations],
        "skipped": list(s.skipped), "as_of": today.isoformat(),
    }
    title = f"Préparation d'un marché de {nature_name(s.nature, 'fr').lower()} — {today.day:02d}/{today.month:02d}/{today.year}"
    calculation = drafts.DraftCalculation(  # the audit trail holds no estimate and no amount
        name=CALCULATION, version=CALCULATION_VERSION, inputs={"nature": s.nature, "category": category,
                                                               "as_of": today.isoformat()},
        output={"procedure": answer.procedure, "committee": answer.committee, "steps": len(answer.steps)})
    return drafts.create_draft("preparation_checklist", checklist_target(s, created_by, today), title, fields,
                               created_by=created_by, calculation=calculation)
