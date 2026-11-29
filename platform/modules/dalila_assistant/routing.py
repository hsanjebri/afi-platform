"""The code router: one route and its parameters from the visitor's redacted words, without a model.

A guided button key gives `guided_choice`. Otherwise the anchor families below are checked in a fixed precedence
(`PRECEDENCE`); the first family with a whole-word (or whole-phrase) match wins. Matching runs after NFKC, Arabic
letter folding (`language.normalize_arabic`), accent removal and casefold, on the text and on its Arabic-letter
form when the caller has one (Arabizi converted). Nothing matched gives "uncertain": only then may a model pick.

Parameters:
- lot ids from « lot 12 », « l'lot 12 », « القطعة 12 », « 9at3a 12 » (ids are positive; at most three, in order);
- the zone, for the routes that need one, from the first concept of `dalila_semantic.map_concepts` that carries a
  zone code, when the mapping is `ok` or `degraded`; otherwise the conversation's focus zone. At most one
  `map_concepts` call per turn, and none for the routes that do not use a zone (equipment maps its own features);
- `features_text` (the redacted text) for `equipment`.
"""
import re
import unicodedata
from functools import cache
from typing import Literal

from modules.dalila_assistant.models import MAX_FOCUS_LOTS, RouteName
from modules.dalila_assistant.routes.base import AssistantState, RouteCall
from modules.dalila_semantic import contract as dalila_semantic
from modules.language import contract as language

FamilyRoute = Literal["study", "incentives", "activity", "equipment", "knowledge", "compare_lots", "next_lot",
                      "lot_facts", "zone_facts", "find_land"]

PRECEDENCE: tuple[FamilyRoute, ...] = (
    "study", "incentives", "activity", "equipment", "knowledge", "compare_lots", "next_lot", "lot_facts",
    "zone_facts", "find_land")

# the routes whose tool takes a zone: only these spend the turn's one map_concepts call
ZONE_ROUTES: frozenset[RouteName] = frozenset({"zone_facts", "activity", "incentives"})

# anchor words and phrases per route and per language; "derja" is Maghrebi Arabic in Arabic letters, "arabizi" in
# Latin letters with the 3/7/9 digits. Entries are normalised exactly like the text before matching.
FAMILIES: dict[FamilyRoute, dict[str, tuple[str, ...]]] = {
    "study": {
        "fr": ("étude", "études", "pdf", "étude de projet", "fiche projet"),
        "en": ("study", "feasibility", "pdf", "project study"),
        "de": ("studie", "machbarkeitsstudie", "pdf"),
        "tr": ("etüt", "fizibilite", "pdf", "proje çalışması"),
        "ar": ("دراسة", "الدراسة", "دراسه"),
        "derja": ("الدراسة متاع", "دراسة المشروع"),
        "arabizi": ("dirasa", "derasa", "drasa", "eddirasa"),
    },
    "incentives": {
        "fr": ("avantage", "avantages", "incitation", "incitations", "prime", "primes", "subvention", "exonération"),
        "en": ("incentive", "incentives", "benefit", "benefits", "subsidy", "grant", "tax break"),
        "de": ("förderung", "anreiz", "anreize", "vergünstigung", "zuschuss"),
        "tr": ("teşvik", "teşvikler", "hibe", "muafiyet"),
        "ar": ("حوافز", "حافز", "امتيازات", "امتياز", "منحة", "إعفاء"),
        "derja": ("المزايا", "الامتيازات"),
        "arabizi": ("7awafez", "7awafiz", "imtiyazat", "emtiyazat", "min7a"),
    },
    "activity": {
        "fr": ("activité", "activités", "installer", "autorisé", "autorisée", "interdit", "interdite", "permis"),
        "en": ("activity", "activities", "allowed", "permitted", "forbidden", "set up"),
        "de": ("tätigkeit", "aktivität", "erlaubt", "verboten", "ansiedeln"),
        "tr": ("faaliyet", "izin", "yasak", "kurmak"),
        "ar": ("نشاط", "النشاط", "أنشطة", "مسموح", "ممنوع", "مرخص"),
        "derja": ("نجم نعمل", "مسموح بيه"),
        "arabizi": ("nachat", "nechat", "nchat", "mesmou7", "masmou7", "mamnou3"),
    },
    "equipment": {
        "fr": ("eau", "gaz", "port", "électricité", "assainissement", "fibre", "services", "équipement",
               "équipements"),
        "en": ("water", "gas", "electricity", "port", "sewage", "services", "utilities", "equipment"),
        "de": ("wasser", "gas", "strom", "hafen", "abwasser", "infrastruktur"),
        "tr": ("su", "gaz", "elektrik", "doğalgaz", "liman", "altyapı"),
        "ar": ("ماء", "مياه", "غاز", "كهرباء", "ميناء", "تطهير", "خدمات", "تجهيزات"),
        "derja": ("الضو", "الما"),
        "arabizi": ("dhaw", "edhaw", "thaw", "el ma", "mina", "kahraba", "khadamet"),
    },
    "knowledge": {
        "fr": ("documents", "document", "procédure", "procédures", "dossier", "démarche", "démarches", "papiers"),
        "en": ("documents", "document", "procedure", "paperwork", "application file", "requirements"),
        "de": ("unterlagen", "dokumente", "verfahren", "antrag"),
        "tr": ("belge", "belgeler", "prosedür", "başvuru"),
        "ar": ("وثائق", "الوثائق", "إجراءات", "الإجراءات", "ملف"),
        "derja": ("الأوراق", "الكواغط"),
        "arabizi": ("wathayeq", "wathaye9", "ejraat", "lwra9", "elwra9", "kwaghet"),
    },
    "compare_lots": {
        "fr": ("compare", "comparer", "comparaison", "différence entre"),
        "en": ("compare", "comparison", "difference between", "versus"),
        "de": ("vergleich", "vergleichen", "vergleiche"),
        "tr": ("karşılaştır", "karşılaştırma"),
        "ar": ("قارن", "مقارنة", "الفرق بين"),
        "derja": ("قارنلي", "شنوة الفرق"),
        "arabizi": ("9aren", "qaren", "9arenli", "far9", "el far9"),
    },
    "next_lot": {
        "fr": ("suivant", "suivante", "prochain", "lot d'après", "l'autre lot"),
        "en": ("next", "next one", "following one"),
        "de": ("nächste", "nächstes", "nächsten"),
        "tr": ("sonraki", "bir sonraki"),
        "ar": ("التالي", "التالية", "الموالية", "الموالي"),
        "derja": ("اللي بعدو", "إلي بعدها", "اللي بعدها"),
        "arabizi": ("elli ba3dou", "eli ba3dou", "elli ba3do", "eli ba3do", "elli ba3dha", "lokhra"),
    },
    "lot_facts": {
        "fr": ("ce lot", "cette parcelle", "ce terrain-là", "ce lot-là"),
        "en": ("this lot", "this plot", "that lot", "that plot"),
        "de": ("dieses grundstück", "diese parzelle"),
        "tr": ("bu arsa", "bu parsel"),
        "ar": ("هذه القطعة", "هذه القطعه"),
        "derja": ("القطعة هذي", "هالقطعة", "القطعة هاذي"),
        "arabizi": ("el9at3a hedhi", "9at3a hedhi", "el 9at3a hedhi", "lot hedha"),
    },
    "zone_facts": {
        "fr": ("zone", "zones", "zone industrielle"),
        "en": ("zone", "industrial zone", "industrial estate", "park"),
        "de": ("gebiet", "gewerbegebiet", "industriegebiet", "zone"),
        "tr": ("bölge", "sanayi bölgesi", "osb"),
        "ar": ("منطقة", "المنطقة", "المنطقة الصناعية"),
        "derja": ("المنطقة هاذي", "الزونة"),
        "arabizi": ("mante9a", "manti9a", "mantqa", "zouna", "ezzouna"),
    },
    "find_land": {
        "fr": ("je cherche", "cherche", "terrain", "terrains", "lot de terrain"),
        "en": ("i need land", "looking for", "land", "plot of land"),
        "de": ("ich suche", "grundstück", "suche"),
        "tr": ("arıyorum", "arsa", "arazi"),
        "ar": ("ابحث", "أبحث", "أرض", "ارض"),
        "derja": ("نحب", "نلوج", "نحوس"),
        "arabizi": ("n7eb", "nheb", "n7ib", "nlawej", "n7aws", "ardh", "ard"),
    },
}

# one area figure with its unit: « 5000 m2 », « 5 000 m² », « 2 ha », « 3000 متر »
_AREA = re.compile(
    r"\d[\d .,]*\s*(?:m2|m 2|metres?|meters?|metres carres|m\b|ha\b|hectares?|متر|امتار|مترا|م2|هكتار)",
    re.UNICODE)
# a lot keyword, an optional number sign, then one or more numbers joined by « , », « et », « and », « و »...
_LOT_KEYWORD = (r"(?:\blots?|\bparcelles?|\bplots?|\bgrundstucke?|\barsa|قطعه|قطع|\b(?:el|l)?\s?9[ia]t3a)")
_NUMBER = r"\d+\b(?!\s*(?:m2|m\b|ha\b|metres?|meters?|متر|م2))"
_LOT = re.compile(
    _LOT_KEYWORD + r"\s*(?:n°|no|n|nr|numero|number|#|رقم|r9am|ra9m)?\.?\s*"
    r"(" + _NUMBER + r"(?:\s*(?:,|et|and|und|ve|و|w|&|-)\s*" + _NUMBER + r")*)",
    re.UNICODE)
_ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل")
_WORD = re.compile(r"\w+", re.UNICODE)


def normalize(text: str) -> str:
    """NFKC, Arabic letter folding, no accents, casefold, apostrophes as spaces."""
    folded = language.normalize_arabic(text)
    stripped = "".join(c for c in unicodedata.normalize("NFKD", folded) if unicodedata.category(c) != "Mn")
    return unicodedata.normalize("NFC", stripped).casefold().replace("'", " ").replace("’", " ")


def _variants(token: str) -> frozenset[str]:
    """A token and its forms without one Arabic clitic prefix, or without a Latin plural « s »."""
    forms = {token}
    if any("؀" <= c <= "ۿ" for c in token):
        forms.update(token[len(p):] for p in _ARABIC_PREFIXES if token.startswith(p) and len(token) - len(p) >= 2)
    elif len(token) > 3 and token.endswith("s"):
        forms.add(token[:-1])
    return frozenset(forms)


@cache
def _phrases() -> dict[FamilyRoute, tuple[tuple[str, ...], ...]]:
    return {route: tuple(tuple(_WORD.findall(normalize(entry))) for entries in table.values() for entry in entries)
            for route, table in FAMILIES.items()}


def _matches(tokens: list[frozenset[str]], phrase: tuple[str, ...]) -> bool:
    if not phrase:
        return False
    width = len(phrase)
    return any(all(phrase[i] in tokens[start + i] for i in range(width)) for start in range(len(tokens) - width + 1))


def family_of(text: str, arabic_text: str | None = None) -> FamilyRoute | None:
    """The first family in `PRECEDENCE` anchored in the text (or its Arabic form), or None.

    A numbered lot anchors `lot_facts` at its place in the precedence; an area figure anchors `find_land`."""
    sources = [source for source in (text, arabic_text) if source]
    token_lists = [[_variants(t) for t in _WORD.findall(normalize(source))] for source in sources]
    phrases = _phrases()
    for route in PRECEDENCE:
        if any(_matches(tokens, phrase) for tokens in token_lists for phrase in phrases[route]):
            return route
        if route == "lot_facts" and any(lot_ids(source) for source in sources):
            return route
        if route == "find_land" and any(_AREA.search(normalize(source)) for source in sources):
            return route
    return None


def lot_ids(text: str) -> tuple[int, ...]:
    """Positive lot numbers named in the text, in order, without duplicates, at most three."""
    found: list[int] = []
    for match in _LOT.finditer(normalize(text)):
        for number in re.findall(r"\d+", match.group(1)):
            value = int(number)
            if value > 0 and value not in found:
                found.append(value)
    return tuple(found[:MAX_FOCUS_LOTS])


def zone_code(text: str, state: AssistantState) -> int | None:
    """The first mapped concept carrying a zone code (one `map_concepts` call), else the focus zone."""
    try:
        mapping = dalila_semantic.map_concepts(text)
    except dalila_semantic.SemanticError:
        return state.focus_zone_code
    if mapping.status in ("ok", "degraded"):
        for concept in mapping.matched:
            if concept.zone_code is not None:
                return concept.zone_code
    return state.focus_zone_code


def classify(text: str, arabic_text: str | None, state: AssistantState,
             choice: str | None) -> RouteCall | Literal["uncertain"]:
    """The route and parameters for one turn, from code alone; "uncertain" when no family matched."""
    if choice is not None:
        return RouteCall(route="guided_choice", zone_code=state.focus_zone_code)
    if not text or not text.strip():
        return "uncertain"
    route = family_of(text, arabic_text)
    if route is None:
        return "uncertain"
    lots = lot_ids(text) or (lot_ids(arabic_text) if arabic_text else ())
    zone = zone_code(text, state) if route in ZONE_ROUTES else state.focus_zone_code
    return RouteCall(route=route, zone_code=zone, lot_ids=lots, query=text,
                     features_text=text if route == "equipment" else None)
