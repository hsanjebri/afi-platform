"""What the legal assistant remembers between two questions: references only, merged by the conversation contract.

An amount is never stored, never inherited and never a reference: a tender or lot value that the question writes as an
amount answers the turn statelessly, and the amount of a turn stays in that turn."""
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from modules.proc_conversation import contract as conversation
from modules.proc_conversation.contract import ConversationState, Named
from modules.proc_legal_assistant import nature as nature_module
from modules.proc_legal_assistant.models import AskRequest, AssistantAnswer
from modules.proc_legal_assistant.nature import NatureResult
from modules.proc_legal_assistant.parsing import Parsed, TargetRef

logger = logging.getLogger(__name__)

ASSISTANT = "legal"


@dataclass
class LegalTurn:
    """One turn: what to answer with (`parsed`, `remembered_nature`, `required_procedure`) and how to close it."""
    parsed: Parsed
    owner_id: str | None = None
    conversation_id: str | None = None
    continued: bool = False
    state: ConversationState = field(default_factory=ConversationState)
    references: ConversationState | None = None
    saving: bool = False
    ask_reason: str | None = None
    remembered_nature: NatureResult | None = None
    required_procedure: bool = False
    language: str | None = None  # the explicit language the person asked for, if any

    @property
    def active(self) -> bool:
        return self.owner_id is not None and self.conversation_id is not None

    def close(self, answer: AssistantAnswer) -> AssistantAnswer:
        """Save the state this turn proves and hand back the answer with its conversation id."""
        if not self.active:
            return answer
        if not self.saving:  # answered statelessly: the state stays as it was
            return answer.model_copy(update={"conversation_id": self.conversation_id if self.continued else None})
        new_state = self.state
        refs = self.references
        if refs is not None and answer.outcome == "answered":
            new_state = self._merged(refs, tuple(answer.sections), tender_used="tender" in answer.sections,
                                     article_used="article" in answer.sections)
        elif refs is not None and answer.outcome == "needs_input" and answer.reason == "amount_missing":
            new_state = self._merged(refs, self.state.sections, tender_used=True, article_used=True)
        assert self.owner_id is not None and self.conversation_id is not None
        conversation.save(ASSISTANT, self.owner_id, self.conversation_id, new_state)
        return answer.model_copy(update={"conversation_id": self.conversation_id})

    def _merged(self, refs: ConversationState, sections: tuple, *, tender_used: bool,
                article_used: bool) -> ConversationState:
        article = refs.article if article_used and len(self.parsed.articles) == 1 \
            and refs.article in self.parsed.articles else None
        tender = refs.tender if tender_used else None
        fields = {"tender": tender, "lot": refs.lot if tender is not None else None, "sections": sections,
                  "article": article, "nature": refs.nature,
                  "category": refs.category if refs.nature is not None else None, "language": refs.language}
        try:
            return ConversationState(**{k: v for k, v in fields.items() if v is not None})
        except ValidationError:
            logger.warning("conversation state not saved: merged references refused")
            return self.state


def _amount_target(question: str, parsed: Parsed, cues: conversation.Cues) -> bool:
    """R11: a tender or lot value the question writes as an amount, whether the parser kept it or the cues saw it."""
    if cues.reference_amount:
        return True
    for target in parsed.targets:
        for value in (target.tender, target.lot):
            if value is not None and conversation.is_amount(question, value):
                return True
    return False


def _repair_amount(parsed: Parsed, cues: conversation.Cues) -> Parsed:
    """The parser reads every leftover number as the amount: take back what the cues show is not one."""
    amount, problem = parsed.amount, parsed.amount_problem
    cued = {*cues.tenders, *([cues.lot] if cues.lot is not None else [])}
    if amount is not None and any(amount == value for value in cued):
        amount = None
    if not cues.has_amount and not cues.has_bare:  # digits inside words, or a cued reference the parser missed
        amount, problem = None, None
    return parsed.model_copy(update={"amount": amount, "amount_problem": problem})


def _named(request: AskRequest, parsed: Parsed, cues: conversation.Cues, english: bool) -> Named:
    tenders = [t.tender for t in parsed.targets if t.tender is not None]
    if request.tender is not None:
        tenders.append(request.tender)
    tenders.extend(cues.tenders)
    lots = [t.lot for t in parsed.targets if t.lot is not None]
    if request.lot is not None:
        lots.append(request.lot)
    if cues.lot is not None:
        lots.append(cues.lot)
    distinct_lots = tuple(dict.fromkeys(lots))
    articles = tuple(dict.fromkeys([*parsed.articles, *cues.articles]))
    nature = nature_module.resolve(request.question, None, english=english)
    return Named(tenders=tuple(dict.fromkeys(tenders)), lot=distinct_lots[0] if len(distinct_lots) == 1 else None,
                 article=articles[0] if len(articles) == 1 else None, article_count=len(articles),
                 nature=nature.nature, category=nature.category if nature.nature else None, language=cues.language)


def open_turn(request: AskRequest, parsed: Parsed, owner_id: str | None, english: bool = False) -> LegalTurn:
    """Steps 1 to 7 of the legal turn; `owner_id=None` changes nothing and saves nothing."""
    question = request.question
    cues = conversation.read_cues(question)
    if owner_id is None:
        return LegalTurn(parsed=parsed, language=cues.language)
    turn = conversation.begin(ASSISTANT, owner_id, request.conversation_id)
    base = LegalTurn(parsed=parsed, owner_id=owner_id, conversation_id=turn.conversation_id,
                     continued=turn.continued, state=turn.state, language=cues.language)
    if _amount_target(question, parsed, cues):  # R11: as today, no inheritance, no save
        return base
    repaired = _repair_amount(parsed, cues)
    named = _named(request, repaired, cues, english)
    res = conversation.resolve(turn.state, cues, named)
    if not res.valid or res.references is None:  # R10: as today, no save
        return base
    refs = res.references
    base.references = refs
    base.language = refs.language
    base.saving = True
    base.parsed = repaired
    if res.missing_tender:
        base.ask_reason = "target_missing"
        return base
    if res.unclear_number:
        base.ask_reason = "number_unclear"
        return base

    targets, articles = list(repaired.targets), list(repaired.articles)
    if not any(t.tender is not None for t in targets) and refs.tender is not None:
        targets = [TargetRef(tender=refs.tender, lot=refs.lot)]  # inherited, or cued but missed by the parser
    if not articles and refs.article is not None:
        articles = [refs.article]
    base.parsed = repaired.model_copy(update={"targets": targets, "articles": articles})

    assisted = cues.tender_anaphora or cues.article_anaphora or cues.correction or cues.continuation
    names_tender_or_article = bool(named.tenders) or named.article_count > 0
    base.required_procedure = "procedure" in turn.state.sections and (
        cues.correction or (cues.continuation and not names_tender_or_article))
    if assisted and "nature" in res.inherited and repaired.amount is not None \
            and nature_module.detect_nature(question, english=english) is None and refs.nature is not None:
        it = nature_module.detect_it(question)
        category = nature_module.category_of(refs.nature, it) if it is not None else refs.category
        base.remembered_nature = NatureResult(nature=refs.nature, category=category, source="conversation")
    return base
