"""The merge of the stored state, the cues read in the question and the references the question names (R1 to R10).

R11 (an amount is never a reference) is applied by the adapters before this function: no amount value reaches `Named`.
"""
import logging

from pydantic import ValidationError

from modules.proc_conversation.contract import ConversationState, Cues, Named, Resolution

logger = logging.getLogger(__name__)


def resolve(state: ConversationState, cues: Cues, named: Named) -> Resolution:
    assisted = cues.tender_anaphora or cues.article_anaphora or cues.correction or cues.continuation
    binding = cues.tender_anaphora or cues.correction or cues.continuation
    carrying = cues.correction or cues.continuation
    unclear = assisted and cues.has_bare

    named_tenders = set(named.tenders)
    named_days = set(named.days)
    inherited: set[str] = set()

    # R6: language is sticky, and the only thing a fresh question inherits.
    language = named.language
    if language is None and state.language is not None:
        language = state.language
        inherited.add("language")

    # R6b: format is sticky when no new format is named (#156)
    # "standard" is a reset keyword: it clears the sticky format (stores None)
    fmt = named.format or cues.format
    if fmt == "standard":
        fmt = None   # explicit reset: don't inherit from state, and store None
    elif fmt is None and state.format is not None:
        fmt = state.format
        inherited.add("format")

    can_inherit = assisted and not unclear
    missing_tender = cues.tender_anaphora and not named_tenders and state.tender is None

    tender: int | None = None
    lot: int | None = None
    if len(named_tenders) == 1:  # R1; a named tender without a lot clears the stored lot (R9)
        tender, lot = next(iter(named_tenders)), named.lot
    elif not named_tenders:
        if can_inherit and binding and state.tender is not None:  # R2
            tender = state.tender
            inherited.add("tender")
            lot = state.lot
            if state.lot is not None:
                inherited.add("lot")
        elif can_inherit and named.lot is not None and state.tender is not None:  # R9
            tender = state.tender
            inherited.add("tender")
        if named.lot is not None and tender is not None:
            if "lot" in inherited:
                inherited.discard("lot")
            lot = named.lot
    # R8: two or more distinct named tenders: nothing for tender and lot.

    article = named.article
    if article is None and can_inherit and (cues.article_anaphora or carrying) and named.article_count == 0 \
            and state.article is not None:
        article = state.article
        inherited.add("article")

    days = None
    if len(named_days) == 1:
        days = next(iter(named_days))
    elif not named_days and can_inherit and carrying and state.evaluation_max_days is not None:
        days = state.evaluation_max_days
        inherited.add("evaluation_max_days")

    nature = named.nature
    category = named.category
    if can_inherit and carrying and named.nature is None and state.nature is not None:
        nature = state.nature
        inherited.add("nature")
        if category is None and state.category is not None:
            category = state.category
            inherited.add("category")
    if nature is None:
        category = None  # a category never without its nature

    reuse_route = cues.correction and not unclear and (state.topic is not None or bool(state.sections))

    merged = {
        "tender": tender, "lot": lot, "article": article, "evaluation_max_days": days, "nature": nature,
        "category": category, "language": language, "format": fmt,
    }
    flags = {"inherited": frozenset(inherited), "reuse_route": reuse_route, "missing_tender": missing_tender,
             "unclear_number": unclear}
    try:  # R10: validated last
        references = ConversationState(**{key: value for key, value in merged.items() if value is not None})
    except ValidationError as exc:
        fields = sorted({str(err["loc"][0]) if err["loc"] else "state" for err in exc.errors()})
        logger.warning("conversation merge refused: fields=%s", ",".join(fields))
        return Resolution(references=None, valid=False, **{**flags, "inherited": frozenset(), "reuse_route": False})
    return Resolution(references=references, valid=True, **flags)
