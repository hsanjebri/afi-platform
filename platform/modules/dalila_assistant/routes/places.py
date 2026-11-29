"""Routes `zone_facts`, `lot_facts`, `compare_lots` and `next_lot`: recorded place facts, from the public allowlist.

Each route reads the `dalila_tools` sheets (read only) and copies only the fields of `place_fields` (the public study
PDF's fields). Tables, sentences and refusals are written by code; the model may only word the answer (checked later).
People read AFI's lot number (with the zone when two lots share it), never the database lot id: that id stays in
`RouteCall.lot_ids` and `focus.lot_ids`, and no output model given to the model carries it.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from modules.dalila_assistant.models import Focus, RouteName
from modules.dalila_assistant.routes import place_fields as pf
from modules.dalila_assistant.routes.base import RouteCall, RouteContext, RouteResult
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools import contract as _tools_contract
from modules.dalila_tools.contract import ConfigError, DataChanged, DataNotImported, DataVersion, SubjectNotFound

LANGS: tuple[Lang, ...] = ("fr", "ar", "en", "de", "tr")
_tools: Any = _tools_contract   # tests swap this for a fake with the same five functions

NEEDS_INPUT_TEXT: dict[str, dict[Lang, str]] = {
    "unknown_zone": {
        "fr": "Je ne trouve pas cette zone parmi les zones industrielles présentées par l'AFI. Quelle zone vous "
              "intéresse ?",
        "ar": "لم أجد هذه المنطقة ضمن المناطق الصناعية التي تعرضها الوكالة. ما المنطقة التي تهمك؟",
        "en": "I cannot find this area among the industrial areas AFI presents. Which area are you interested in?",
        "de": "Ich finde dieses Gebiet nicht unter den Industriegebieten der AFI. Welches Gebiet interessiert Sie?",
        "tr": "Bu bölgeyi AFI'nin sunduğu sanayi bölgeleri arasında bulamadım. Hangi bölge ilginizi çekiyor?",
    },
    "unknown_lot": {
        "fr": "Je ne trouve pas ce lot dans les données de l'AFI. Pouvez-vous préciser le lot ?",
        "ar": "لم أجد هذه القطعة في معطيات الوكالة. هل يمكنك تحديد القطعة؟",
        "en": "I cannot find this plot in AFI's data. Could you tell me which plot you mean?",
        "de": "Ich finde diese Parzelle nicht in den Daten der AFI. Welche Parzelle meinen Sie?",
        "tr": "Bu parseli AFI verilerinde bulamadım. Hangi parseli kastettiğinizi belirtir misiniz?",
    },
    "no_zone": {
        "fr": "De quelle zone industrielle parlez-vous ? Vous pouvez aussi choisir une zone avec la recherche guidée.",
        "ar": "عن أي منطقة صناعية تتحدث؟ يمكنك أيضا اختيار منطقة عبر البحث الموجه.",
        "en": "Which industrial area do you mean? You can also pick an area with the guided search.",
        "de": "Welches Industriegebiet meinen Sie? Sie können auch über die geführte Suche ein Gebiet wählen.",
        "tr": "Hangi sanayi bölgesini kastediyorsunuz? Rehberli aramayla da bir bölge seçebilirsiniz.",
    },
    "no_lot": {
        "fr": "De quel lot parlez-vous ? Vous pouvez aussi lancer une recherche de terrain.",
        "ar": "عن أي قطعة تتحدث؟ يمكنك أيضا البدء في البحث عن أرض.",
        "en": "Which plot do you mean? You can also start a land search.",
        "de": "Welche Parzelle meinen Sie? Sie können auch eine Grundstückssuche starten.",
        "tr": "Hangi parseli kastediyorsunuz? Bir arsa araması da başlatabilirsiniz.",
    },
    "need_two_lots": {
        "fr": "Indiquez au moins deux lots à comparer.",
        "ar": "حدد قطعتين على الأقل للمقارنة.",
        "en": "Please name at least two plots to compare.",
        "de": "Bitte nennen Sie mindestens zwei Parzellen zum Vergleich.",
        "tr": "Karşılaştırmak için en az iki parsel belirtin.",
    },
    "too_many_lots": {
        "fr": "Je compare au plus trois lots à la fois. Lesquels voulez-vous garder ?",
        "ar": "أقارن ثلاث قطع على الأكثر في كل مرة. أيها تريد الإبقاء عليها؟",
        "en": "I compare at most three plots at a time. Which ones do you want to keep?",
        "de": "Ich vergleiche höchstens drei Parzellen auf einmal. Welche möchten Sie behalten?",
        "tr": "Aynı anda en fazla üç parsel karşılaştırırım. Hangilerini tutmak istersiniz?",
    },
    "no_ranked_list": {
        "fr": "Je n'ai pas encore de lots proposés à parcourir. Lancez d'abord une recherche de terrain.",
        "ar": "ليست لدي بعد قطع مقترحة لتصفحها. ابدأ أولا بالبحث عن أرض.",
        "en": "I have no proposed plots to go through yet. Start a land search first.",
        "de": "Es gibt noch keine vorgeschlagenen Parzellen zum Durchblättern. Starten Sie zuerst eine "
              "Grundstückssuche.",
        "tr": "Henüz gezilecek önerilmiş parsel yok. Önce bir arsa araması başlatın.",
    },
    "no_next_lot": {
        "fr": "C'était le dernier des lots proposés. Vous pouvez relancer une recherche.",
        "ar": "كانت تلك آخر قطعة مقترحة. يمكنك إعادة البحث.",
        "en": "That was the last of the proposed plots. You can search again.",
        "de": "Das war die letzte der vorgeschlagenen Parzellen. Sie können erneut suchen.",
        "tr": "Bu, önerilen parsellerin sonuncusuydu. Yeniden arama yapabilirsiniz.",
    },
}

UNAVAILABLE_TEXT: dict[Lang, str] = {
    "fr": "Les données des zones ne sont pas disponibles pour le moment. Réessayez un peu plus tard.",
    "ar": "معطيات المناطق غير متوفرة حاليا. أعد المحاولة بعد قليل.",
    "en": "Area data is not available right now. Please try again a little later.",
    "de": "Die Gebietsdaten sind gerade nicht verfügbar. Bitte versuchen Sie es etwas später erneut.",
    "tr": "Bölge verileri şu anda kullanılamıyor. Lütfen biraz sonra tekrar deneyin.",
}

ZONE_TEXT: dict[Lang, str] = {
    "fr": "Voici les informations enregistrées par l'AFI pour la zone {zone}.",
    "ar": "إليك المعطيات التي سجلتها الوكالة للمنطقة {zone}.",
    "en": "Here is what AFI has recorded for the area {zone}.",
    "de": "Hier sind die von der AFI erfassten Angaben zum Gebiet {zone}.",
    "tr": "AFI'nin {zone} bölgesi için kaydettiği bilgiler şunlardır.",
}
LOT_TEXT: dict[Lang, str] = {
    "fr": "Voici les informations enregistrées par l'AFI pour le lot {lot} de la zone {zone}.",
    "ar": "إليك المعطيات التي سجلتها الوكالة للقطعة {lot} في المنطقة {zone}.",
    "en": "Here is what AFI has recorded for plot {lot} in the area {zone}.",
    "de": "Hier sind die von der AFI erfassten Angaben zur Parzelle {lot} im Gebiet {zone}.",
    "tr": "AFI'nin {zone} bölgesindeki {lot} parseli için kaydettiği bilgiler şunlardır.",
}
COMPARE_TEXT: dict[Lang, str] = {
    "fr": "Voici côte à côte les informations enregistrées par l'AFI pour {lots}.",
    "ar": "إليك جنبا إلى جنب المعطيات التي سجلتها الوكالة لـ{lots}.",
    "en": "Here are AFI's recorded facts side by side for {lots}.",
    "de": "Hier sind die von der AFI erfassten Angaben nebeneinander für {lots}.",
    "tr": "AFI'nin {lots} için kaydettiği bilgiler yan yana şunlardır.",
}
_AND: dict[Lang, str] = {"fr": " et ", "ar": " و", "en": " and ", "de": " und ", "tr": " ve "}

PROMPT_HINT: dict[Lang, str] = {
    "fr": "Présente brièvement ces informations enregistrées par l'AFI, sans rien ajouter qui ne soit dans les faits.",
    "ar": "قدم باختصار هذه المعطيات المسجلة لدى الوكالة، دون إضافة أي شيء غير موجود في الوقائع.",
    "en": "Briefly present these facts recorded by AFI, adding nothing that is not in the facts.",
    "de": "Stellen Sie diese von der AFI erfassten Angaben kurz vor, ohne etwas hinzuzufügen.",
    "tr": "AFI'nin kaydettiği bu bilgileri kısaca sunun, olgularda olmayan hiçbir şey eklemeyin.",
}

ZONE_OPAQUE = frozenset({"zone.name_fr", "zone.name_ar"})
LOT_OPAQUE = frozenset({"zone.name_fr", "zone.name_ar", "lot.lot_number"})
COMPARE_OPAQUE = frozenset({"lots.zone.name_fr", "lots.zone.name_ar", "lots.lot.lot_number"})


class _Stop(Exception):
    def __init__(self, result: RouteResult):
        self.result = result


def needs_input(reason: str) -> RouteResult:
    return RouteResult(output=pf.PlaceNeedsInput(reason=reason), outcome="needs_input",
                       code_text=dict(NEEDS_INPUT_TEXT[reason]), model_words=False)


def unavailable(reason: str) -> RouteResult:
    return RouteResult(output=pf.PlaceUnavailable(reason=reason), outcome="unavailable",
                       code_text=dict(UNAVAILABLE_TEXT), model_words=False)


def _same_version(versions: list[DataVersion]) -> None:
    if len({(v.run_id, v.content_digest) for v in versions}) > 1:
        raise DataChanged("the sheets come from different imports")


def _read(fn: Callable[[], Any], not_found: str) -> Any:
    try:
        return fn()
    except SubjectNotFound:
        raise _Stop(needs_input(not_found)) from None
    except DataNotImported:
        raise _Stop(unavailable("not_imported")) from None
    except (DataChanged, ConfigError):
        raise _Stop(unavailable("data_changed")) from None


def _known_kinds() -> set[str]:
    return set(_read(_tools.amenity_kinds, "unknown_zone").values())


def _lot_output(lot_id: int) -> tuple[pf.LotFactsOutput, DataVersion, int | None]:
    sheet = _read(lambda: _tools.lot_sheet(lot_id=lot_id), "unknown_lot")
    found = _read(lambda: _tools.lot_proximity(lot_id=lot_id), "unknown_lot")
    _read(lambda: _same_version([sheet.data_version, found.data_version]), "unknown_lot")
    return pf.lot_facts(sheet, found.kinds, _known_kinds()), sheet.data_version, sheet.lot.zone_code


def _texts(template: dict[Lang, str], **by_lang: Callable[[Lang], str]) -> dict[Lang, str]:
    return {lang: template[lang].format(**{key: make(lang) for key, make in by_lang.items()}) for lang in LANGS}


def _lot_result(lot_id: int, ctx: RouteContext) -> RouteResult:
    output, _, zone_code = _lot_output(lot_id)
    return RouteResult(
        output=output, blocks=[pf.lot_table(output, ctx.language)],
        code_text=_texts(LOT_TEXT, lot=lambda lang: pf.lot_display(output.lot, lang),
                         zone=lambda lang: pf.zone_display(output.zone, lang)),
        focus=Focus(zone_code=zone_code, lot_ids=[lot_id]), model_words=True)


def run_zone_facts(call: RouteCall, ctx: RouteContext) -> RouteResult:
    code = call.zone_code if call.zone_code is not None else ctx.state.focus_zone_code
    if code is None:
        return needs_input("no_zone")
    sheet = _read(lambda: _tools.zone_sheet(zone_code=code), "unknown_zone")
    found = _read(lambda: _tools.zone_proximity(zone_code=code), "unknown_zone")
    _read(lambda: _same_version([sheet.data_version, found.data_version]), "unknown_zone")
    output = pf.zone_facts(sheet, found, _known_kinds())
    return RouteResult(
        output=output, blocks=[pf.zone_table(output, ctx.language)],
        code_text=_texts(ZONE_TEXT, zone=lambda lang: pf.zone_display(output.zone, lang)),
        focus=Focus(zone_code=code), model_words=True)


def run_lot_facts(call: RouteCall, ctx: RouteContext) -> RouteResult:
    if call.lot_ids:
        return _lot_result(call.lot_ids[0], ctx)
    if ctx.state.focus_lot_ids:
        return _lot_result(ctx.state.focus_lot_ids[0], ctx)
    return needs_input("no_lot")


def run_compare_lots(call: RouteCall, ctx: RouteContext) -> RouteResult:
    ids = list(dict.fromkeys(call.lot_ids))
    if len(ids) > pf.MAX_FOCUS_LOTS:
        return needs_input("too_many_lots")
    if len(ids) < 2:
        return needs_input("need_two_lots")
    built = [_lot_output(lot_id) for lot_id in ids]
    _read(lambda: _same_version([version for _, version, _ in built]), "unknown_lot")
    output = pf.LotComparisonOutput(lots=[item for item, _, _ in built])
    zones = {zone for _, _, zone in built}

    def names(lang: Lang) -> str:
        titles = [pf.lot_title(item, lang) for item in output.lots]
        if len(set(titles)) < len(titles):   # the same number in two zones: the zone tells them apart
            titles = [pf.lot_title(item, lang, with_zone=True) for item in output.lots]
        return _AND[lang].join([", ".join(titles[:-1]), titles[-1]])

    return RouteResult(
        output=output, blocks=[pf.comparison_table(output, ctx.language)], code_text=_texts(COMPARE_TEXT, lots=names),
        focus=Focus(zone_code=zones.pop() if len(zones) == 1 else None, lot_ids=ids), model_words=True)


def next_listed_lot(call: RouteCall, ctx: RouteContext) -> int | str:
    """The lot after the current one among the (at most three) ranked lots, or the needs-input reason.
    A lot id resolved by the references step wins; otherwise the cursor (None = the first lot) moves forward."""
    listed = ctx.state.listed_lot_ids
    if call.lot_ids:
        return call.lot_ids[0] if call.lot_ids[0] in listed else "no_next_lot"
    if not listed:
        return "no_ranked_list"
    position = (ctx.state.cursor if ctx.state.cursor is not None else 0) + 1
    return listed[position] if 0 < position < len(listed) else "no_next_lot"


def run_next_lot(call: RouteCall, ctx: RouteContext) -> RouteResult:
    target = next_listed_lot(call, ctx)
    if isinstance(target, str):
        return needs_input(target)
    return _lot_result(target, ctx)


def _guarded(runner: Callable[[RouteCall, RouteContext], RouteResult]):
    def run(call: RouteCall, ctx: RouteContext) -> RouteResult:
        try:
            return runner(call, ctx)
        except _Stop as stop:
            return stop.result
    return run


@dataclass(frozen=True)
class PlaceRoute:
    name: RouteName
    description_fr: str
    output_model: type[BaseModel]
    opaque_fields: frozenset[str]
    runner: Callable[[RouteCall, RouteContext], RouteResult]
    model_words: bool = True
    prompt_hint: dict[Lang, str] = field(default_factory=lambda: dict(PROMPT_HINT))

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        return _guarded(self.runner)(call, ctx)


DEFINITIONS: dict[RouteName, PlaceRoute] = {
    "zone_facts": PlaceRoute(
        name="zone_facts", output_model=pf.ZoneFactsOutput, opaque_fields=ZONE_OPAQUE, runner=run_zone_facts,
        description_fr="Informations enregistrées sur une zone industrielle : superficie, lots, emplois, distances au "
                       "port, à l'aéroport et à la gare, services et équipements."),
    "lot_facts": PlaceRoute(
        name="lot_facts", output_model=pf.LotFactsOutput, opaque_fields=LOT_OPAQUE, runner=run_lot_facts,
        description_fr="Informations enregistrées sur un lot précis et sa zone : numéro, superficie, distances et "
                       "services proches."),
    "compare_lots": PlaceRoute(
        name="compare_lots", output_model=pf.LotComparisonOutput, opaque_fields=COMPARE_OPAQUE,
        runner=run_compare_lots,
        description_fr="Comparer côte à côte deux ou trois lots : superficie, zone et distances enregistrées."),
    "next_lot": PlaceRoute(
        name="next_lot", output_model=pf.LotFactsOutput, opaque_fields=LOT_OPAQUE, runner=run_next_lot,
        description_fr="Passer au lot suivant parmi les lots proposés par la recherche guidée."),
}
