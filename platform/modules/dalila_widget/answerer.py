"""dalila_widget answerer: the deterministic conversation port. Fixed rules, fixed templates, numbers formatted by
code, no model. Every answer is provisional and cites the rows or aggregates it used."""
from modules.dalila_data.contract import Zone
from modules.dalila_tools.contract import AggregateRef, CountSource, DataNotImported, DataVersion, RowRef, SubjectNotFound
from modules.dalila_widget import phrases
from modules.dalila_widget.models import (
    AggregateSource, AnswerSource, ConversationAnswer, ConversationRequest, FollowUp, Language, RowSource,
)
from modules.dalila_widget.ports import DalilaReads

ANSWERER_NAME = "deterministic-v1"
LOT_LIST_LIMIT = 5
PROXIMITY_KIND_LIMIT = 3
AMBIGUOUS_ZONE_LIMIT = 3


def _version(version: DataVersion | None) -> str | None:
    return version.finished_at.isoformat() if version is not None else None


def _row(ref: RowRef, version: DataVersion | None) -> RowSource:
    return RowSource(table=ref.table, column=ref.column, row=ref.value, data_version=_version(version))


def _aggregate(ref: AggregateRef, version: DataVersion | None) -> AggregateSource:
    return AggregateSource(table=ref.table, filter=ref.filter, count=ref.count, data_version=_version(version))


def _from_count(source: CountSource, version: DataVersion | None) -> list[AnswerSource]:
    """A count maps to its rows or to its one aggregate, never to nothing."""
    if source.aggregate is not None:
        return [_aggregate(source.aggregate, version)]
    return [_row(ref, version) for ref in source.rows]


def _dedupe(sources: list[AnswerSource]) -> list[AnswerSource]:
    seen, unique = set(), []
    for source in sources:
        key = source.model_dump_json()
        if key not in seen:
            seen.add(key)
            unique.append(source)
    return unique


class DeterministicAnswerer:
    """Implements `ConversationPort` on the Dalila reads."""

    def __init__(self, reads: DalilaReads):
        self._reads = reads

    # ---- port ---------------------------------------------------------------------------------------------------

    def answer(self, request: ConversationRequest) -> ConversationAnswer:
        language = request.context.language
        try:
            return self._resolve(request, language)
        except DataNotImported:
            return self._build(language, phrases.TEMPLATES[language]["not_imported"], [], [])
        except RuntimeError as exc:
            # dalila_data raises a plain RuntimeError when its schema was never migrated: no import either
            if "is not migrated" not in str(exc):
                raise
            return self._build(language, phrases.TEMPLATES[language]["not_imported"], [], [])
        except SubjectNotFound:  # the text never depends on the reason: hidden and unknown look the same
            return self._neutral(language, [])

    # ---- resolution ---------------------------------------------------------------------------------------------

    def _resolve(self, request: ConversationRequest, language: Language) -> ConversationAnswer:
        context = request.context
        if context.lot_id is not None:
            return self._lot(context.lot_id, language)
        zone_code = context.zone_code
        if zone_code is None:
            matches = self._zones_named_in(request.question)
            if len(matches) > 1:
                return self._ambiguous(matches, language)
            zone_code = matches[0].code if matches else None
        if zone_code is None:
            return self._help(language)
        question_words = phrases.words(request.question)
        if question_words & phrases.keywords("lots"):
            return self._lots(zone_code, language)
        if question_words & phrases.keywords("proximity"):
            return self._proximity(zone_code, language)
        return self._zone(zone_code, language)

    def _zones_named_in(self, question: str) -> list[Zone]:
        """The visible zone whose name is the longest whole-word match; several zones of the same length are all kept."""
        padded = f" {phrases.normalize(question)} "
        best_length, best = 0, {}
        for zone in self._reads.visible_zones():
            for name in (zone.name_fr, zone.name_ar):
                normalized = phrases.normalize(name or "")
                if not normalized or f" {normalized} " not in padded:
                    continue
                if len(normalized) > best_length:
                    best_length, best = len(normalized), {}
                if len(normalized) == best_length:
                    best[zone.code] = zone
        return list(best.values())

    # ---- answers ------------------------------------------------------------------------------------------------

    def _lot(self, lot_id: int, language: Language) -> ConversationAnswer:
        sheet = self._reads.lot_sheet(lot_id)
        t = phrases.TEMPLATES[language]
        lot = sheet.lot
        number = lot.lot_number or t["lot_fallback"].format(id=lot.lot_id)
        zone = self._zone_label(sheet.zone.code, sheet.zone.name_fr, sheet.zone.name_ar, language)
        if lot.area is None:
            text = t["lot_summary_no_area"].format(lot=number, zone=zone)
        else:
            text = t["lot_summary"].format(lot=number, zone=zone, column=lot.area_column,
                                           area=phrases.format_number(lot.area, language))
        sources = [_row(ref, sheet.data_version) for ref in lot.sources]
        return self._build(language, text, sources, [])

    def _zone(self, zone_code: int, language: Language) -> ConversationAnswer:
        sheet = self._reads.zone_sheet(zone_code)
        t = phrases.TEMPLATES[language]
        name = self._zone_label(sheet.code, sheet.name_fr, sheet.name_ar, language)
        count = phrases.format_number(sheet.lot_count, language)
        if sheet.area_total is None:
            text = t["zone_summary_no_area"].format(zone=name, count=count)
        else:
            text = t["zone_summary"].format(zone=name, area=phrases.format_number(sheet.area_total, language),
                                            count=count)
        used = {"code", "name_fr", "name_ar", "area_total", "lot_count"}
        sources: list[AnswerSource] = []
        for citation in sheet.citations:
            if citation.field in used:
                sources += _from_count(citation.source, sheet.data_version)
        follow_ups = self._follow_ups(name, language, ("follow_lots", "follow_proximity"))
        return self._build(language, text, _dedupe(sources), follow_ups)

    def _lots(self, zone_code: int, language: Language) -> ConversationAnswer:
        result = self._reads.search_lots(zone_code, LOT_LIST_LIMIT)
        if result.total == 0:  # a hidden zone, an unknown zone and a zone without lots all land here
            return self._neutral(language, _from_count(result.total_source, result.data_version))
        t = phrases.TEMPLATES[language]
        items = []
        for lot in result.lots:
            number = lot.lot_number or t["lot_fallback"].format(id=lot.lot_id)
            if lot.area is None:
                items.append(t["lot_item_no_area"].format(number=number))
            else:
                items.append(t["lot_item"].format(number=number, area=phrases.format_number(lot.area, language)))
        name = self._zone_name(zone_code, language)
        text = t["lots_found"].format(zone=name or t["zone_fallback"].format(code=zone_code),
                                      total=phrases.format_number(result.total, language), items="; ".join(items))
        sources = _from_count(result.total_source, result.data_version)  # the rows, or one aggregate if truncated
        follow_ups = self._follow_ups(name, language, ("follow_zone", "follow_proximity"))
        return self._build(language, text, sources, follow_ups)

    def _proximity(self, zone_code: int, language: Language) -> ConversationAnswer:
        result = self._reads.zone_proximity(zone_code)
        t = phrases.TEMPLATES[language]
        name = self._zone_name(zone_code, language)
        zone = name or t["zone_fallback"].format(code=zone_code)
        items, sources = [], []
        for kind in result.kinds[:PROXIMITY_KIND_LIMIT]:
            label = t[f"kind_{kind.kind}"]
            if kind.nearest_km is None:
                items.append(t["distance_unknown"].format(kind=label))
            else:
                items.append(t["distance_item"].format(kind=label, km=phrases.format_number(kind.nearest_km, language)))
            sources += [_row(ref, result.data_version) for ref in kind.sources]
            if kind.absence_source is not None:
                sources += _from_count(kind.absence_source, result.data_version)
        text = (t["proximity"].format(zone=zone, items="; ".join(items)) if items
                else t["proximity_none"].format(zone=zone))
        follow_ups = self._follow_ups(name, language, ("follow_zone", "follow_lots"))
        return self._build(language, text, _dedupe(sources), follow_ups)

    def _ambiguous(self, zones: list[Zone], language: Language) -> ConversationAnswer:
        t = phrases.TEMPLATES[language]
        follow_ups = []
        for zone in sorted(zones, key=lambda z: z.code)[:AMBIGUOUS_ZONE_LIMIT]:
            label = self._zone_label(zone.code, zone.name_fr, zone.name_ar, language)
            follow_ups.append(FollowUp(label=label, question=t["choose_question"].format(zone=label)))
        return self._build(language, t["ambiguous"], [], follow_ups)

    def _help(self, language: Language) -> ConversationAnswer:
        return self._build(language, phrases.TEMPLATES[language]["help"], [], self._help_follow_ups(language))

    def _neutral(self, language: Language, sources: list[AnswerSource]) -> ConversationAnswer:
        return self._build(language, phrases.TEMPLATES[language]["neutral"], sources, self._help_follow_ups(language))

    # ---- helpers ------------------------------------------------------------------------------------------------

    @staticmethod
    def _help_follow_ups(language: Language) -> list[FollowUp]:
        t = phrases.TEMPLATES[language]
        return [FollowUp(label=t[f"help_label_{i}"], question=t[f"help_question_{i}"]) for i in (1, 2, 3)]

    @staticmethod
    def _follow_ups(name: str | None, language: Language, names: tuple[str, ...]) -> list[FollowUp]:
        if name is None:
            return []
        t = phrases.TEMPLATES[language]
        return [FollowUp(label=t[f"{n}_label"], question=t[f"{n}_question"].format(zone=name)) for n in names]

    @staticmethod
    def _name_of(name_fr: str | None, name_ar: str | None, language: Language) -> str | None:
        """Arabic uses the Arabic name; French and English use the French name (the data has no English names)."""
        order = (name_ar, name_fr) if language == "ar" else (name_fr, name_ar)
        return next((n.strip() for n in order if n and n.strip()), None)

    def _zone_label(self, code: int, name_fr: str | None, name_ar: str | None, language: Language) -> str:
        return self._name_of(name_fr, name_ar, language) or phrases.TEMPLATES[language]["zone_fallback"].format(code=code)

    def _zone_name(self, code: int, language: Language) -> str | None:
        for zone in self._reads.visible_zones():
            if zone.code == code:
                return self._name_of(zone.name_fr, zone.name_ar, language)
        return None

    @staticmethod
    def _build(language: Language, text: str, sources: list[AnswerSource], follow_ups: list[FollowUp]) -> ConversationAnswer:
        return ConversationAnswer(text=text, language=language, sources=sources, follow_ups=follow_ups,
                                  provisional=True, answerer=ANSWERER_NAME)
