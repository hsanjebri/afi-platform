"""dalila_widget phrases: the fr, ar and en templates of the deterministic answerer, its keyword sets and the number
format. Words only: every number is formatted by code and passed in. No state code is given a meaning and no price is
phrased here."""
import re
import unicodedata
from decimal import Decimal

PROVISIONAL_PREFIX = {
    "fr": "[Réponse provisoire] ",
    "ar": "[إجابة مؤقتة] ",
    "en": "[Provisional answer] ",
}

TEMPLATES: dict[str, dict[str, str]] = {
    "fr": {
        "help": "Je peux renseigner sur les zones industrielles et leurs lots : surface, nombre de lots, distance au "
                "port, à l'aéroport et à la gare. Indiquez le nom d'une zone. Les réponses sont provisoires et "
                "reposent sur les données importées.",
        "neutral": "Aucune information trouvée pour cette zone ou ce lot dans les données disponibles.",
        "not_imported": "Les données ne sont pas encore disponibles.",
        "ambiguous": "Plusieurs zones correspondent à votre question. Laquelle voulez-vous dire ?",
        "zone_fallback": "n° {code}",
        "lot_fallback": "n° {id}",
        "lot_summary": "Lot {lot} de la zone {zone} : surface enregistrée ({column}) : {area}.",
        "lot_summary_no_area": "Lot {lot} de la zone {zone} : surface non renseignée.",
        "zone_summary": "Zone {zone} : surface totale enregistrée (area_total) : {area} ; nombre de lots "
                        "enregistrés : {count}.",
        "zone_summary_no_area": "Zone {zone} : surface totale non renseignée ; nombre de lots enregistrés : {count}.",
        "lots_found": "Zone {zone} : nombre de lots enregistrés : {total}. Premiers lots : {items}.",
        "lot_item": "{number} (surface {area})",
        "lot_item_no_area": "{number}",
        "proximity": "Zone {zone} : distances enregistrées : {items}.",
        "proximity_none": "Zone {zone} : aucune distance enregistrée.",
        "distance_item": "{kind} : {km} km",
        "distance_unknown": "{kind} : non renseignée",
        "kind_port": "port",
        "kind_airport": "aéroport",
        "kind_station": "gare",
        "help_label_1": "Une zone",
        "help_question_1": "Que sais-tu d'une zone industrielle ?",
        "help_label_2": "Les lots",
        "help_question_2": "Quels lots dans une zone industrielle ?",
        "help_label_3": "Les distances",
        "help_question_3": "Quelle distance au port d'une zone industrielle ?",
        "follow_zone_label": "Résumé de la zone",
        "follow_zone_question": "Parle-moi de la zone {zone}",
        "follow_lots_label": "Les lots",
        "follow_lots_question": "Quels lots dans la zone {zone} ?",
        "follow_proximity_label": "Les distances",
        "follow_proximity_question": "Quelle distance au port de la zone {zone} ?",
        "choose_question": "Parle-moi de la zone {zone}",
    },
    "ar": {
        "help": "يمكنني تقديم معلومات عن المناطق الصناعية ومقاسمها: المساحة وعدد المقاسم والمسافة إلى الميناء والمطار "
                "والمحطة. اذكر اسم المنطقة. الإجابات مؤقتة وتعتمد على البيانات المستوردة.",
        "neutral": "لم يتم العثور على معلومات حول هذه المنطقة أو هذا المقسم في البيانات المتاحة.",
        "not_imported": "البيانات غير متاحة بعد.",
        "ambiguous": "عدة مناطق تطابق سؤالك. أي منها تقصد؟",
        "zone_fallback": "رقم {code}",
        "lot_fallback": "رقم {id}",
        "lot_summary": "المقسم {lot} من المنطقة {zone}: المساحة المسجلة ({column}): {area}.",
        "lot_summary_no_area": "المقسم {lot} من المنطقة {zone}: المساحة غير مسجلة.",
        "zone_summary": "المنطقة {zone}: المساحة الجملية المسجلة (area_total): {area}؛ عدد المقاسم المسجلة: {count}.",
        "zone_summary_no_area": "المنطقة {zone}: المساحة الجملية غير مسجلة؛ عدد المقاسم المسجلة: {count}.",
        "lots_found": "المنطقة {zone}: عدد المقاسم المسجلة: {total}. أولى المقاسم: {items}.",
        "lot_item": "{number} (المساحة {area})",
        "lot_item_no_area": "{number}",
        "proximity": "المنطقة {zone}: المسافات المسجلة: {items}.",
        "proximity_none": "المنطقة {zone}: لا توجد مسافات مسجلة.",
        "distance_item": "{kind}: {km} كم",
        "distance_unknown": "{kind}: غير مسجلة",
        "kind_port": "الميناء",
        "kind_airport": "المطار",
        "kind_station": "المحطة",
        "help_label_1": "منطقة",
        "help_question_1": "ماذا تعرف عن منطقة صناعية؟",
        "help_label_2": "المقاسم",
        "help_question_2": "ما هي المقاسم في منطقة صناعية؟",
        "help_label_3": "المسافات",
        "help_question_3": "ما المسافة إلى الميناء من منطقة صناعية؟",
        "follow_zone_label": "ملخص المنطقة",
        "follow_zone_question": "حدثني عن منطقة {zone}",
        "follow_lots_label": "المقاسم",
        "follow_lots_question": "ما هي المقاسم في منطقة {zone}؟",
        "follow_proximity_label": "المسافات",
        "follow_proximity_question": "ما المسافة إلى الميناء من منطقة {zone}؟",
        "choose_question": "حدثني عن منطقة {zone}",
    },
    "en": {
        "help": "I can tell you about the industrial zones and their lots: area, number of lots, distance to the "
                "port, the airport and the station. Name a zone. Answers are provisional and rest on the imported "
                "data.",
        "neutral": "No information found for this zone or lot in the available data.",
        "not_imported": "The data is not available yet.",
        "ambiguous": "Several zones match your question. Which one do you mean?",
        "zone_fallback": "no. {code}",
        "lot_fallback": "no. {id}",
        "lot_summary": "Lot {lot} of zone {zone}: recorded area ({column}): {area}.",
        "lot_summary_no_area": "Lot {lot} of zone {zone}: area not recorded.",
        "zone_summary": "Zone {zone}: recorded total area (area_total): {area}; number of recorded lots: {count}.",
        "zone_summary_no_area": "Zone {zone}: total area not recorded; number of recorded lots: {count}.",
        "lots_found": "Zone {zone}: number of recorded lots: {total}. First lots: {items}.",
        "lot_item": "{number} (area {area})",
        "lot_item_no_area": "{number}",
        "proximity": "Zone {zone}: recorded distances: {items}.",
        "proximity_none": "Zone {zone}: no distance recorded.",
        "distance_item": "{kind}: {km} km",
        "distance_unknown": "{kind}: not recorded",
        "kind_port": "port",
        "kind_airport": "airport",
        "kind_station": "station",
        "help_label_1": "A zone",
        "help_question_1": "What do you know about an industrial zone?",
        "help_label_2": "The lots",
        "help_question_2": "Which lots are in an industrial zone?",
        "help_label_3": "Distances",
        "help_question_3": "How far is an industrial zone from the port?",
        "follow_zone_label": "Zone summary",
        "follow_zone_question": "Tell me about zone {zone}",
        "follow_lots_label": "The lots",
        "follow_lots_question": "Which lots are in zone {zone}?",
        "follow_proximity_label": "Distances",
        "follow_proximity_question": "How far is zone {zone} from the port?",
        "choose_question": "Tell me about zone {zone}",
    },
}

# Intent keywords per language, matched as whole words on the normalized question (any language's set applies).
INTENT_KEYWORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "fr": {
        "lots": ("lot", "lots", "terrain", "terrains", "parcelle", "parcelles"),
        "proximity": ("distance", "distances", "proche", "près", "port", "aéroport", "gare"),
    },
    "en": {
        "lots": ("lot", "lots", "plot", "plots", "land"),
        "proximity": ("distance", "near", "nearest", "close", "port", "airport", "station"),
    },
    "ar": {
        "lots": ("قطعة", "قطع", "مقسم", "مقاسم", "القطعة", "القطع", "المقسم", "المقاسم"),
        "proximity": ("قرب", "بعد", "مسافة", "ميناء", "مطار", "محطة", "المسافة", "الميناء", "المطار", "المحطة"),
    },
}

_TATWEEL = "ـ"
_NOT_WORD = re.compile(r"[^\w]+")


def normalize(text: str) -> str:
    """Casefold, strip Latin accents and Arabic diacritics and tatweel, turn punctuation into spaces, collapse spaces."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    kept = "".join(c for c in decomposed if c != _TATWEEL and not unicodedata.combining(c))
    return _NOT_WORD.sub(" ", kept).strip()


def words(text: str) -> frozenset[str]:
    return frozenset(normalize(text).split())


def keywords(intent: str) -> frozenset[str]:
    """The normalized keywords of an intent, over every language."""
    return frozenset(w for table in INTENT_KEYWORDS.values() for k in table[intent] for w in normalize(k).split())


def format_number(value: Decimal | int, language: str) -> str:
    """fr and ar: narrow no-break space thousands and comma decimal; en: comma thousands and dot decimal. Western digits."""
    text = format(Decimal(value), "f")
    sign = "-" if text.startswith("-") else ""
    whole, _, fraction = text.lstrip("-").partition(".")
    thousands, decimal = ("," , ".") if language == "en" else (" ", ",")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    return sign + thousands.join(groups) + (decimal + fraction if fraction else "")
