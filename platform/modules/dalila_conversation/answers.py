"""dalila_conversation answers: the code-written answer of each free-text route, from one read-only tool each.

`build_answer` calls the tool of the route, writes the text from fixed sentences, copies the citations from the tool
output and lists every figure it printed as a fact. The text is the safe answer: it is what the visitor reads when a
model-written version fails the gate (`gate.answer_gate_problems`). No tool decides, reserves or sends anything (BF18),
and a route with no written source says so instead of stating a rule.
"""
import logging
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from modules.agent.contract import Fact
from modules.dalila_activities import contract as activities
from modules.dalila_conversation.contract import (
    MAX_CHOSEN_LOTS, MAX_QUOTE_CHARS, AnswerCitation, DialogueState, Outcome, Route, RuleKind,
)
from modules.dalila_conversation.free_texts import FREE_TEXTS
from modules.dalila_conversation.route_free_text import RoutedIntent
from modules.dalila_semantic import contract as semantic
from modules.dalila_study import contract as study
from modules.dalila_tools import contract as tools
from modules.dalila_tools.contract import SubjectNotFound

log = logging.getLogger("dalila_conversation")

KNOWLEDGE_K = 3
RULE_KINDS: tuple[str, ...] = ("legal", "contractual", "internal", "recommendation")
MAX_ZONES_LISTED = 8


class CodeAnswer(BaseModel):
    """The answer of a route written by code: text, the figures it prints, its citations and its outcome."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    route: Route
    outcome: Outcome
    text: str
    facts: tuple[Fact, ...] = ()
    citations: tuple[AnswerCitation, ...] = ()
    lot_ids: tuple[int, ...] = ()            # lots the answer talks about, for the map (#32)
    focus_lot_id: int | None = Field(default=None, ge=1)
    study_lot_id: int | None = Field(default=None, ge=1)   # a PDF tag is offered for this lot only
    chosen_lot_ids: tuple[int, ...] | None = None          # the new list of chosen lots after a comparison, else None
    passages: tuple[str, ...] = ()           # untrusted excerpts a model may be shown (public ones only), as data


class _Facts:
    """The figures a text prints, each as a tool fact the gate can place."""

    def __init__(self, tool: str) -> None:
        self.tool, self.items = tool, []

    def add(self, display: object, path: str, kind: str = "number") -> str:
        text = str(display)
        self.items.append(Fact(token=f"⟦F{len(self.items) + 1}⟧", display=text, kind=kind,  # type: ignore[arg-type]
                               source="tool", tool=self.tool, path=path))
        return text


def _t(key: str, language: str, **holes: object) -> str:
    text = FREE_TEXTS[key][language]
    return text.format(**holes) if holes else text


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _zone_names() -> dict[int, str]:
    """Recorded zone names by code (French, else Arabic); a zone with no name has none here."""
    names: dict[int, str] = {}
    for group in tools.group_lots(by="zone").groups:
        if group.key is not None and (group.zone_name_fr or group.zone_name_ar):
            names[group.key] = group.zone_name_fr or group.zone_name_ar or ""
    return names


def _unavailable(route: Route, language: str) -> CodeAnswer:
    return CodeAnswer(route=route, outcome="fallback", text=_t("unavailable_data", language))


def _question(route: Route, key: str, language: str) -> CodeAnswer:
    return CodeAnswer(route=route, outcome="question", text=_t(key, language))


def _refused(route: Route, key: str, language: str, **holes: object) -> CodeAnswer:
    return CodeAnswer(route=route, outcome="refused", text=_t(key, language, **holes))


def _no_source(route: Route, language: str, key: str = "no_source") -> CodeAnswer:
    return CodeAnswer(route=route, outcome="no_source", text=_t(key, language))


# ---- activities ----------------------------------------------------------------------------------------------------

def _activity_citations(answer: activities.ActivityAnswer, stale: bool) -> tuple[AnswerCitation, ...]:
    out = []
    for cite in answer.citations:
        kind = cite.rule_kind if cite.rule_kind in RULE_KINDS else "contractual"
        out.append(AnswerCitation(document=cite.file_name, page=cite.page if cite.page >= 1 else None,
                                  quote=cite.quote[:MAX_QUOTE_CHARS], rule_kind=kind,  # type: ignore[arg-type]
                                  version=f"sha256:{cite.sha256[:12]}", stale=stale))
    return tuple(out)


def _activities(intent: RoutedIntent, state: DialogueState) -> CodeAnswer:
    language = state.language
    zone = intent.zone_code if intent.zone_code is not None else state.zone_code
    if zone is None:
        return _question("activities", "need_zone", language)
    if not intent.activity:
        return _question("activities", "need_activity", language)
    try:
        found = activities.check_activity(zone, intent.activity)
    except activities.ZoneNotFound:
        return _no_source("activities", language)
    except ValueError:
        return _question("activities", "need_activity", language)
    except Exception as exc:
        log.warning("activity check failed: %s", type(exc).__name__)
        return _unavailable("activities", language)
    facts = _Facts("check_activity")
    zone_text = facts.add(found.zone_code, "zone_code", "identifier")
    if found.answer == "not_confirmed":
        return CodeAnswer(route="activities", outcome="no_source", facts=tuple(facts.items),
                          text=_t("activity_not_confirmed", language, zone=zone_text))
    if found.answer == "unknown":
        if found.candidates:
            return CodeAnswer(route="activities", outcome="question", facts=tuple(facts.items),
                              text=_t("activity_candidates", language, activity=intent.activity,
                                      candidates=", ".join(found.candidates)))
        return CodeAnswer(route="activities", outcome="no_source", facts=tuple(facts.items),
                          text=_t("activity_unknown", language, zone=zone_text, activity=intent.activity))
    stale = found.stale_because is not None
    parts = [_t(f"activity_{found.answer}", language, zone=zone_text, activity=found.query)]
    if found.conditions:
        parts.append(" ".join(found.conditions))
    if stale:
        parts.append(_t("activity_stale", language, reason=found.stale_because))
    elif found.confirmation_id is None:
        parts.append(_t("activity_to_validate", language))
    cited = _activity_citations(found, stale)
    for kind in dict.fromkeys(cite.rule_kind for cite in cited):
        key = f"rule_{kind}"
        if key in FREE_TEXTS:
            parts.append(_t(key, language))
    return CodeAnswer(route="activities", outcome="answered", text=" ".join(parts), facts=tuple(facts.items),
                      citations=cited)


# ---- knowledge -----------------------------------------------------------------------------------------------------

def _knowledge_citation(passage: semantic.KnowledgePassage) -> AnswerCitation:
    citation = passage.citation
    page = citation.get("page")
    version = citation.get("version")
    kind = citation.get("kind") if citation.get("kind") in RULE_KINDS else "internal"
    return AnswerCitation(
        document=(passage.title or passage.source or passage.document_id)[:200] or passage.document_id[:200],
        page=page if isinstance(page, int) and not isinstance(page, bool) and page >= 1 else None,
        quote=" ".join(passage.excerpt.split())[:MAX_QUOTE_CHARS], rule_kind=kind,  # type: ignore[arg-type]
        version=str(version)[:100] if version is not None else None, stale=citation.get("stale") is True)


def _knowledge(question: str, state: DialogueState) -> CodeAnswer:
    language = state.language
    try:
        result = semantic.search_knowledge(question, k=KNOWLEDGE_K)
    except semantic.InputRefused:
        return _question("knowledge", "need_activity", language)
    except Exception as exc:
        log.warning("knowledge search failed: %s", type(exc).__name__)
        return _unavailable("knowledge", language)
    if result.status == "unavailable":
        return _unavailable("knowledge", language)          # an outage is not « no source »
    if result.status == "empty" or not result.passages:
        return _no_source("knowledge", language)
    cited = tuple(_knowledge_citation(passage) for passage in result.passages)
    lines = [_t("knowledge_found", language)]
    for number, cite in enumerate(cited, start=1):
        lines.append(f"{number}. « {cite.quote} » — {cite.document} ({_t('rule_' + cite.rule_kind, language)})"
                     if f"rule_{cite.rule_kind}" in FREE_TEXTS else f"{number}. « {cite.quote} » — {cite.document}")
    facts = _Facts("search_knowledge")
    for number in range(1, len(cited) + 1):
        facts.add(number, f"passages.{number}", "number")
    public = tuple(" ".join(p.excerpt.split()) for p in result.passages if p.level == "public")
    return CodeAnswer(route="knowledge", outcome="answered", text="\n".join(lines), facts=tuple(facts.items),
                      citations=cited, passages=public)


# ---- incentives ----------------------------------------------------------------------------------------------------

def _incentives(state: DialogueState) -> CodeAnswer:
    language = state.language
    try:
        found = tools.check_incentives()
    except Exception as exc:
        log.warning("incentive catalogue failed: %s", type(exc).__name__)
        return _unavailable("incentives", language)
    if not found.evaluations:
        return _no_source("incentives", language, "no_incentive_source")   # never a stated rule
    facts = _Facts("check_incentives")
    count = facts.add(len(found.evaluations), "evaluations", "number")
    cited = []
    for evaluation in found.evaluations:
        citation = evaluation.entry.citation
        if citation is None:
            continue
        cited.append(AnswerCitation(
            document=f"{citation.text} {citation.article}".strip()[:200] or evaluation.entry.entry_id,
            quote=(citation.quote or "")[:MAX_QUOTE_CHARS], version=citation.version[:100],
            rule_kind=evaluation.entry.label if evaluation.entry.label in RULE_KINDS else "recommendation"))
    return CodeAnswer(route="incentives", outcome="answered" if cited else "no_source",
                      text=_t("incentive_found", language, n=count) if cited else _t("no_incentive_source", language),
                      facts=tuple(facts.items), citations=tuple(cited))


# ---- equipment -----------------------------------------------------------------------------------------------------

def _equipment(question: str, state: DialogueState) -> CodeAnswer:
    language = state.language
    try:
        mapping = semantic.map_concepts(question)
        features = [concept.iri for concept in mapping.matched if concept.kind == "individual"]
        if mapping.status == "unavailable":
            return _unavailable("equipment", language)
        if not features:
            return _question("equipment", "need_equipment", language)
        selection = semantic.zones_for(features)
        names = _zone_names()
    except semantic.InputRefused:
        return _question("equipment", "need_equipment", language)
    except Exception as exc:
        log.warning("equipment lookup failed: %s", type(exc).__name__)
        return _unavailable("equipment", language)
    if not selection.zone_codes:
        return CodeAnswer(route="equipment", outcome="answered", text=_t("equipment_none", language))
    facts = _Facts("zones_for")
    listed = []
    for code in selection.zone_codes[:MAX_ZONES_LISTED]:
        number = facts.add(code, "zone_codes", "identifier")
        listed.append(f"{names[code]} ({number})" if code in names else number)
    text = _t("equipment_found", language, zones=", ".join(listed))
    if selection.truncated or len(selection.zone_codes) > MAX_ZONES_LISTED:
        text += " " + _t("equipment_truncated", language)
    return CodeAnswer(route="equipment", outcome="answered", text=text, facts=tuple(facts.items))


# ---- facts ---------------------------------------------------------------------------------------------------------

def _distances(proximity, language: str, facts: _Facts) -> list[str]:
    lines = []
    for item in proximity:
        kind = _t(f"kind_{item.kind}", language) if f"kind_{item.kind}" in FREE_TEXTS else item.kind
        if item.nearest_km is None:
            lines.append(_t("distance_unknown", language, kind=kind))
        else:
            lines.append(_t("distance_fact", language, kind=kind,
                            km=facts.add(_plain(item.nearest_km), f"proximity.{item.kind}.nearest_km")))
    return lines


def _facts_of_lot(lot_id: int, language: str) -> CodeAnswer:
    try:
        sheet = tools.lot_sheet(lot_id=lot_id)
        proximity = tools.lot_proximity(lot_id=lot_id)
    except SubjectNotFound:
        return CodeAnswer(route="facts", outcome="no_source", text=_t("unknown_lot", language, lot=lot_id))
    except Exception as exc:
        log.warning("lot sheet failed: %s", type(exc).__name__)
        return _unavailable("facts", language)
    facts = _Facts("lot_sheet")
    lot_text = facts.add(sheet.lot.lot_id, "lot.lot_id", "identifier")
    zone_text = facts.add(sheet.zone.code, "zone.code", "identifier")
    if sheet.lot.area is None:
        lines = [_t("lot_fact_no_area", language, lot=lot_text, zone=zone_text)]
    else:
        lines = [_t("lot_fact", language, lot=lot_text, zone=zone_text,
                    area=facts.add(sheet.lot.area, "lot.area"))]
    lines += _distances(proximity.kinds, language, facts)
    return CodeAnswer(route="facts", outcome="answered", text=" ".join(lines), facts=tuple(facts.items),
                      lot_ids=(sheet.lot.lot_id,), focus_lot_id=sheet.lot.lot_id)


def _facts_of_zone(zone_code: int, language: str) -> CodeAnswer:
    try:
        sheet = tools.zone_sheet(zone_code=zone_code)
    except SubjectNotFound:
        return CodeAnswer(route="facts", outcome="no_source", text=_t("unknown_zone", language, zone=zone_code))
    except Exception as exc:
        log.warning("zone sheet failed: %s", type(exc).__name__)
        return _unavailable("facts", language)
    facts = _Facts("zone_sheet")
    lines = [_t("zone_fact", language, zone=facts.add(sheet.code, "code", "identifier"),
                lots=facts.add(sheet.lot_count, "lot_count"))]
    if sheet.area_total is not None:
        lines.append(_t("zone_area", language, area=facts.add(sheet.area_total, "area_total")))
    lines += _distances(sheet.proximity, language, facts)
    return CodeAnswer(route="facts", outcome="answered", text=" ".join(lines), facts=tuple(facts.items))


def _next_lot(state: DialogueState) -> CodeAnswer:
    """« et le suivant ? »: the lot after the focus in the list shown (the first when none is focused)."""
    shown = state.shown_lot_ids
    if state.focus_lot_id in shown:
        index = shown.index(state.focus_lot_id) + 1
    else:
        index = 0
    if not shown or index >= len(shown):
        return _refused("facts", "no_next", state.language)
    return _facts_of_lot(shown[index], state.language)


def _compare(intent: RoutedIntent, state: DialogueState) -> CodeAnswer:
    """« compare avec le lot N »: only a lot of the list shown joins the chosen lots, at most MAX_CHOSEN_LOTS."""
    language, lot = state.language, intent.lot_id
    if lot is None:
        return _question("facts", "need_lot", language)
    if lot not in state.shown_lot_ids:
        return _refused("facts", "compare_not_shown", language, lot=lot)
    chosen = state.chosen_lot_ids
    if lot not in chosen:
        if len(chosen) >= MAX_CHOSEN_LOTS:
            return _refused("facts", "compare_limit", language, max=MAX_CHOSEN_LOTS)
        chosen = (*chosen, lot)
    answer = _facts_of_lot(lot, language)
    if answer.outcome != "answered":
        return answer
    lots = tuple(dict.fromkeys((*([state.focus_lot_id] if state.focus_lot_id else []), lot)))
    return answer.model_copy(update={"chosen_lot_ids": chosen, "lot_ids": lots})


def _facts(intent: RoutedIntent, state: DialogueState) -> CodeAnswer:
    language = state.language
    if intent.relation == "next":
        return _next_lot(state)
    if intent.relation == "compare":
        return _compare(intent, state)
    lot = intent.lot_id if intent.lot_id is not None else state.focus_lot_id
    if intent.lot_id is None and intent.zone_code is not None:
        return _facts_of_zone(intent.zone_code, language)
    if lot is not None:
        return _facts_of_lot(lot, language)
    if state.zone_code is not None:
        return _facts_of_zone(state.zone_code, language)
    return _question("facts", "need_lot", language)


# ---- study ---------------------------------------------------------------------------------------------------------

def _study(intent: RoutedIntent, state: DialogueState) -> CodeAnswer:
    """The project study (#42) is offered for a lot the visitor chose, never for a lot only shown."""
    language = state.language
    lot = intent.lot_id if intent.lot_id is not None else (
        state.focus_lot_id if state.focus_lot_id in state.chosen_lot_ids else
        (state.chosen_lot_ids[-1] if state.chosen_lot_ids else None))
    if lot is None or lot not in state.chosen_lot_ids:
        return _question("study", "study_needs_choice", language)
    try:
        study.compose_study(study.StudyRequest(lot_id=lot, lang="fr" if language not in ("ar", "en") else language))
    except study.StudyNotFound:
        return CodeAnswer(route="study", outcome="no_source", text=_t("unknown_lot", language, lot=lot))
    except Exception as exc:
        log.warning("study unavailable: %s", type(exc).__name__)
        return _unavailable("study", language)
    facts = _Facts("compose_study")
    return CodeAnswer(route="study", outcome="answered", text=_t("study_ready", language, lot=facts.add(lot, "lot_id",
                                                                                                         "identifier")),
                      facts=tuple(facts.items), lot_ids=(lot,), focus_lot_id=lot, study_lot_id=lot)


# ---- entry ---------------------------------------------------------------------------------------------------------

def build_answer(intent: RoutedIntent, state: DialogueState, question: str) -> CodeAnswer:
    """The code answer of the intent's route (every route but `find_land`, which is the guided ranking)."""
    route = intent.route
    if route == "activities":
        return _activities(intent, state)
    if route == "knowledge":
        return _knowledge(question, state)
    if route == "incentives":
        return _incentives(state)
    if route == "equipment":
        return _equipment(question, state)
    if route == "facts":
        return _facts(intent, state)
    if route == "study":
        return _study(intent, state)
    raise ValueError("this route has no code answer")
