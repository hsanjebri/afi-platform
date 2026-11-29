"""Route `equipment`: the zones recorded with every equipment or service the visitor names.

One read-only path, all in code: `dalila_semantic.map_concepts` links the visitor's words to ontology concepts, only
feature individuals (`kind/` and `service/` under `dalila_ontology.INDIVIDUALS`) are kept, at most `MAX_FEATURES`,
and `dalila_semantic.zones_for` returns the zones holding all of them. Each zone row shows only its code, its name
(French or Arabic, from `zone_sheet`) and its governorate name. The model may word the answer (`model_words=True`);
the table and the code text are written here.
"""
from pydantic import BaseModel, ConfigDict, Field

from modules.dalila_assistant.models import MAX_TABLE_ROWS, Block, ItemBlock, TableBlock
from modules.dalila_assistant.routes.base import RouteCall, RouteContext, RouteResult
from modules.dalila_conversation.contract import Lang
from modules.dalila_ontology import contract as dalila_ontology
from modules.dalila_semantic import contract as dalila_semantic
from modules.dalila_tools import contract as dalila_tools

FEATURE_PREFIXES: tuple[str, ...] = (dalila_ontology.INDIVIDUALS + "kind/", dalila_ontology.INDIVIDUALS + "service/")
MAX_FEATURES = dalila_semantic.MAX_FEATURES
MISSING = "—"


class EquipmentZone(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: int
    name: str
    governorate: str


class EquipmentOutput(BaseModel):
    """What the model may see: the feature labels, the zone rows shown, and whether the list was cut."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    features: list[str] = Field(max_length=MAX_FEATURES)
    zones: list[EquipmentZone] = Field(max_length=MAX_TABLE_ROWS)
    truncated: bool


_COLUMNS: dict[Lang, list[str]] = {
    "fr": ["Code", "Zone", "Gouvernorat"],
    "ar": ["الرمز", "المنطقة", "الولاية"],
    "en": ["Code", "Zone", "Governorate"],
    "de": ["Code", "Zone", "Gouvernorat"],
    "tr": ["Kod", "Bölge", "Vilayet"],
}
_TRUNCATED: dict[Lang, str] = {
    "fr": "Liste tronquée.",
    "ar": "القائمة مختصرة.",
    "en": "List truncated.",
    "de": "Liste gekürzt.",
    "tr": "Liste kısaltıldı.",
}
_FOUND: dict[Lang, str] = {
    "fr": "Voici les zones enregistrées par l'AFI avec : {features}. Zones affichées : {count}.",
    "ar": "هذه المناطق المسجلة لدى الوكالة مع: {features}. عدد المناطق المعروضة: {count}.",
    "en": "Here are the zones AFI records with: {features}. Zones shown: {count}.",
    "de": "Hier sind die bei der AFI erfassten Zonen mit: {features}. Angezeigte Zonen: {count}.",
    "tr": "AFI kayıtlarında şu donanıma sahip bölgeler: {features}. Gösterilen bölge sayısı: {count}.",
}
_NONE: dict[Lang, str] = {
    "fr": "Aucune zone enregistrée avec cet équipement ({features}).",
    "ar": "لا توجد منطقة مسجلة بهذا التجهيز ({features}).",
    "en": "No zone is recorded with this equipment ({features}).",
    "de": "Keine Zone ist mit dieser Ausstattung erfasst ({features}).",
    "tr": "Bu donanıma sahip kayıtlı bölge yok ({features}).",
}
_NEEDS_FEATURE: dict[Lang, str] = {
    "fr": "Je n'ai pas reconnu l'équipement ou le service recherché. Précisez-le (par exemple : port, gare, gaz).",
    "ar": "لم أتعرف على التجهيز أو الخدمة المطلوبة. يرجى التوضيح (مثلا: ميناء، محطة قطار، غاز).",
    "en": "I did not recognise the equipment or service you are looking for. Please name it (for example: port, "
          "railway station, gas).",
    "de": "Ich habe die gesuchte Ausstattung oder Dienstleistung nicht erkannt. Bitte nennen Sie sie (zum Beispiel: "
          "Hafen, Bahnhof, Gas).",
    "tr": "Aradığınız donanımı veya hizmeti tanıyamadım. Lütfen belirtin (örneğin: liman, tren istasyonu, gaz).",
}
_SUGGESTIONS: dict[Lang, str] = {
    "fr": " Pistes possibles : {labels}.",
    "ar": " اقتراحات ممكنة: {labels}.",
    "en": " Possible matches: {labels}.",
    "de": " Mögliche Treffer: {labels}.",
    "tr": " Olası eşleşmeler: {labels}.",
}
_UNAVAILABLE: dict[Lang, str] = {
    "fr": "La recherche par équipement est indisponible pour le moment. Réessayez plus tard.",
    "ar": "البحث حسب التجهيزات غير متاح حاليا. يرجى المحاولة لاحقا.",
    "en": "The equipment search is unavailable right now. Please try again later.",
    "de": "Die Suche nach Ausstattung ist derzeit nicht verfügbar. Bitte versuchen Sie es später erneut.",
    "tr": "Donanım araması şu anda kullanılamıyor. Lütfen daha sonra tekrar deneyin.",
}
_LANGS: tuple[Lang, ...] = ("fr", "ar", "en", "de", "tr")
_SEPARATOR: dict[Lang, str] = {"fr": ", ", "ar": "، ", "en": ", ", "de": ", ", "tr": ", "}


def _is_feature(iri: str) -> bool:
    return iri.startswith(FEATURE_PREFIXES)


def _label(labels: dict[str, str], fallback: str, lang: Lang) -> str:
    return labels.get(lang) or labels.get("fr") or fallback


def _join(lang: Lang, words: list[str]) -> str:
    return _SEPARATOR[lang].join(words)


def _unavailable() -> RouteResult:
    return RouteResult(outcome="unavailable", code_text=dict(_UNAVAILABLE))


def _needs_feature(suggestions: list[dalila_semantic.Suggestion]) -> RouteResult:
    shown = [s for s in suggestions if _is_feature(s.iri)]
    text: dict[Lang, str] = {}
    for lang in _LANGS:
        labels = [_label(s.labels, s.label, lang) for s in shown]
        text[lang] = _NEEDS_FEATURE[lang] + (_SUGGESTIONS[lang].format(labels=_join(lang, labels)) if labels else "")
    blocks: list[Block] = [ItemBlock(text=s.label) for s in shown]
    return RouteResult(outcome="needs_input", code_text=text, blocks=blocks)


def _zone_name(sheet: dalila_tools.ZoneSheet, lang: Lang) -> str:
    if lang == "ar":
        return sheet.name_ar or sheet.name_fr or MISSING
    return sheet.name_fr or sheet.name_ar or MISSING


def _governorate(governorate_id: int | None, lang: Lang, names: dict) -> str:
    if governorate_id is None:
        return MISSING
    found = names.get(governorate_id)
    if found is None:
        return str(governorate_id)
    return found.name_ar if lang == "ar" else found.name_fr


class EquipmentRoute:
    name = "equipment"
    description_fr = ("Zones industrielles qui disposent d'un équipement ou d'un service donné "
                      "(port, gare, gaz naturel, station d'épuration, fibre optique).")
    output_model = EquipmentOutput
    opaque_fields = frozenset({"features", "zones.name", "zones.governorate"})
    model_words = True
    prompt_hint: dict[Lang, str] = {
        "fr": "Présentez les zones qui disposent de l'équipement demandé, sans répéter le tableau.",
        "ar": "قدّم المناطق التي تتوفر فيها التجهيزات المطلوبة دون تكرار الجدول.",
        "en": "Present the zones that have the requested equipment, without repeating the table.",
        "de": "Stellen Sie die Zonen mit der gewünschten Ausstattung vor, ohne die Tabelle zu wiederholen.",
        "tr": "İstenen donanıma sahip bölgeleri tabloyu tekrarlamadan sunun.",
    }

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        text = (call.features_text or call.query or "").strip()
        if not text:
            return _needs_feature([])
        try:
            mapping = dalila_semantic.map_concepts(text, variety=ctx.language)
        except dalila_semantic.InputRefused:
            return _needs_feature([])
        if mapping.status == "unavailable":
            return _unavailable()
        features: dict[str, dalila_semantic.MappedConcept] = {}
        for concept in mapping.matched:
            if _is_feature(concept.iri) and concept.iri not in features and len(features) < MAX_FEATURES:
                features[concept.iri] = concept
        if not features:
            return _needs_feature(mapping.suggestions)
        try:
            selection = dalila_semantic.zones_for(list(features))
        except dalila_semantic.SemanticError:
            return _unavailable()
        try:
            return self._answer(list(features.values()), selection, ctx.language)
        except (dalila_tools.DataNotImported, dalila_tools.DataChanged):
            return _unavailable()

    def _answer(self, concepts: list[dalila_semantic.MappedConcept], selection: dalila_semantic.ZoneSelection,
                lang: Lang) -> RouteResult:
        governorates = dalila_tools.governorate_names()
        sheets: list[dalila_tools.ZoneSheet] = []
        truncated = selection.truncated
        for code in selection.zone_codes:
            if len(sheets) == MAX_TABLE_ROWS:
                truncated = True
                break
            try:
                sheets.append(dalila_tools.zone_sheet(zone_code=code))
            except dalila_tools.SubjectNotFound:
                continue  # a withheld or hidden zone is never shown to a visitor
        labels = {each: [_label(c.labels, c.label, each) for c in concepts] for each in _LANGS}
        if not sheets:
            text = {each: _NONE[each].format(features=_join(each, labels[each])) for each in _LANGS}
            if truncated:
                text = {each: f"{text[each]} {_TRUNCATED[each]}" for each in _LANGS}
            output = EquipmentOutput(features=labels[lang], zones=[], truncated=truncated)
            blocks: list[Block] = [ItemBlock(text=_TRUNCATED[lang])] if truncated else []
            return RouteResult(output=output, outcome="code_answer", code_text=text, blocks=blocks, model_words=True)
        zones = [EquipmentZone(code=sheet.code, name=_zone_name(sheet, lang),
                               governorate=_governorate(sheet.governorate_id, lang, governorates))
                 for sheet in sheets]
        table = TableBlock(columns=list(_COLUMNS[lang]),
                           rows=[[str(zone.code), zone.name, zone.governorate] for zone in zones])
        blocks = [table]
        if truncated:
            blocks.append(ItemBlock(text=_TRUNCATED[lang]))
        text = {}
        for each in _LANGS:
            sentence = _FOUND[each].format(features=_join(each, labels[each]), count=len(zones))
            text[each] = f"{sentence} {_TRUNCATED[each]}" if truncated else sentence
        output = EquipmentOutput(features=labels[lang], zones=zones, truncated=truncated)
        return RouteResult(output=output, outcome="code_answer", code_text=text, blocks=blocks, model_words=True)


DEFINITIONS = {"equipment": EquipmentRoute()}
