"""Ask the data: a question becomes one of a fixed list of metrics, or no number at all.

Deterministic, no model. A number is returned only when every word of the question is understood."""
from datetime import date

from kernel.config import get_settings
from kernel.results import OBSERVED
from modules.insights import ask_catalogue, ask_metrics, geo
from modules.insights.ask_parse import Parsed, Vocabulary, parse
from modules.insights.ask_text import term
from modules.insights.contract import AskAnswer, AskFilters, AskStatus, MetricInfo, ZoneRef
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import TenderLot
from modules.proc_or.contract import ORSettings

_INDUSTRIAL = (term("منطقة صناعية"), term("zone industrielle"))
_CALCULATED = {
    "late_tenders": ask_metrics.late_tenders, "open_tenders": ask_metrics.open_tenders,
    "near_j120_lots": ask_metrics.near_j120_lots, "avg_evaluation_days": ask_metrics.avg_evaluation_days,
}


def _zone_ref(lot: TenderLot) -> ZoneRef:
    code = geo.resolve_governorate(lot.governorate)
    if code is not None:
        return ZoneRef(zone=lot.zone or "", governorate=geo.by_code(code), governorate_text=None)
    return ZoneRef(zone=lot.zone or "", governorate=None, governorate_text=lot.governorate or None)


def _zone_terms(ref: ZoneRef) -> list[tuple[str, ...]]:
    words = term(ref.zone)
    out = [words]
    for lead in _INDUSTRIAL:
        if words[: len(lead)] == lead and len(words) > len(lead):
            out.append(words[len(lead):])
    for fr, ar in geo.ZONE_ALIASES:
        if term(ar) == words:
            out.append(term(fr))
    return [w for w in dict.fromkeys(out) if w]


def build_vocabulary(lots: list[TenderLot]) -> Vocabulary:
    refs: list[ZoneRef] = []
    for lot in lots:
        if lot.zone:
            ref = _zone_ref(lot)
            if ref not in refs:
                refs.append(ref)
    zones = tuple((words, ref) for ref in refs for words in _zone_terms(ref))
    natures = sorted({x.nature for x in lots if x.nature})
    return Vocabulary(
        governorates=tuple(geo.governorate_terms()), zones=zones,
        procedures=tuple((term(n), n) for n in natures if term(n)))


def _gov_name(code: int) -> str:
    return geo.by_code(code).fr


def _zone_label(ref: ZoneRef) -> str:
    place = ref.governorate.fr if ref.governorate else (ref.governorate_text or "-")
    return f"{ref.zone} ({place})"


def _resolve_zone(parsed: Parsed) -> tuple[ZoneRef | None, list[str]]:
    """The one zone named, or the candidates when it is not exactly one."""
    resolved: list[ZoneRef] = []
    for span in parsed.zone_terms:
        refs = list(span)
        if len(refs) > 1:
            refs = [r for r in refs if r.governorate is not None and r.governorate.code in parsed.governorates]
            if len(refs) != 1:
                return None, [_zone_label(r) for r in span]
        if refs[0] not in resolved:
            resolved.append(refs[0])
    if len(resolved) > 1:
        return None, [_zone_label(r) for r in resolved]
    return (resolved[0] if resolved else None), []


def _too_many(parsed: Parsed, allowed: set[str]) -> list[str]:
    out: list[str] = []
    if len(parsed.metrics) > 1:
        out += sorted(m for m in parsed.metrics if m in allowed)
    if len(parsed.governorates) > 1:
        out += [_gov_name(c) for c in sorted(parsed.governorates)]
    for group in (parsed.procedures, parsed.steps):
        if len(group) > 1:
            out += sorted(group)
    if len(parsed.periods) > 1:
        out += [f"{s}..{e}" for s, e in sorted(parsed.periods)]
    return out


def answer(question: str, include_risk: bool, as_of: date | None = None, settings: ORSettings | None = None,
           lots: list[TenderLot] | None = None) -> AskAnswer:
    day = as_of or get_settings().today()
    all_lots = contracts.list_tenders() if lots is None else lots
    available = ask_catalogue.available(include_risk)

    def refuse(status: AskStatus, terms: list[str] | None = None, candidates: list[str] | None = None,
               metric: MetricInfo | None = None, filters: AskFilters | None = None,
               with_places: bool = False) -> AskAnswer:
        return AskAnswer(
            status=status, as_of=day, metric=metric, filters=filters or AskFilters(),
            unknown_terms=terms or [], candidates=candidates or [], available_metrics=available,
            governorates=list(geo.GOVERNORATES) if with_places else [])

    parsed = parse(question, build_vocabulary(all_lots), day)
    if parsed.negations:
        return refuse("not_understood", list(parsed.negations), with_places=True)
    zone, zone_candidates = _resolve_zone(parsed)
    many = list(parsed.ambiguous) + _too_many(parsed, {m.id for m in available}) + zone_candidates
    if zone is not None and zone.governorate is not None and parsed.governorates \
            and zone.governorate.code not in parsed.governorates:
        many += [zone.zone, zone.governorate.fr] + [_gov_name(c) for c in sorted(parsed.governorates)]
    if many:
        return refuse("ambiguous", candidates=many)
    if parsed.leftovers:
        status: AskStatus = "unknown_place" if parsed.leftovers_after_place_word else "not_understood"
        return refuse(status, list(parsed.leftovers), with_places=True)
    if not parsed.metrics:
        return refuse("out_of_scope")
    info = next(m for m in ask_catalogue.CATALOGUE if m.id in parsed.metrics)
    if info.risk and not include_risk:
        return refuse("restricted")
    period = next(iter(parsed.periods), None)
    filters = AskFilters(
        governorate=geo.by_code(next(iter(parsed.governorates))) if parsed.governorates else None,
        zone=zone, procedure=next(iter(parsed.procedures), None), step=next(iter(parsed.steps), None),
        start=period[0] if period else None, end=period[1] if period else None)
    asked = [name for name, value in (
        ("governorate", filters.governorate), ("zone", filters.zone), ("procedure", filters.procedure),
        ("step", filters.step), ("period", period)) if value is not None]
    refused = [name for name in asked if name not in info.filters]
    if refused:
        return refuse("unsupported_filter", candidates=refused, metric=info, filters=filters)
    selected = ask_metrics.select(all_lots, filters)
    if info.id == "completion_forecast":
        forecast = ask_metrics.forecast_metric(selected, all_lots, day, settings)
        return AskAnswer(
            status="answered" if forecast.forecast_lots else "no_data", as_of=day, metric=info, filters=filters,
            lots=forecast.lots if forecast.forecast_lots else None,
            forecast=forecast if forecast.forecast_lots else None, label=forecast.label,
            available_metrics=available)
    value, counted = _CALCULATED[info.id](selected, day)
    return AskAnswer(
        status="answered" if value is not None else "no_data", as_of=day, metric=info, filters=filters,
        value=value, lots=counted if value is not None else None, label=OBSERVED, available_metrics=available)
