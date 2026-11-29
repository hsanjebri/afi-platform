"""The code router: one route and its parameters from the visitor's redacted words, without a model.

A guided button key gives `guided_choice`. Otherwise the anchor families below are checked in a fixed precedence
(`PRECEDENCE`); the first family with a whole-word (or whole-phrase) match wins. Matching runs after NFKC, Arabic
letter folding (`language.normalize_arabic`), accent removal and casefold, on the text and on its Arabic-letter
form when the caller has one (Arabizi converted). Nothing matched gives "uncertain": only then may a model pick.

Parameters:
- lot numbers from « lot 05 », « l'lot A1 », « القطعة 05 », « 9at3a 14 » (at most three, in order). They are AFI's
  lot numbers, the ones people read, never database ids: each is mapped to its database id here (`lots_for`),
  scoped by the zone named in the question, else by the listed lots and the focus zone. A number found in two
  zones, or found nowhere without a named zone, asks for the zone (`LotQuestion`); a number absent from the named
  zone says so;
- the zone, for the routes that need one, from the first concept of `dalila_semantic.map_concepts` that carries a
  zone code, when the mapping is `ok` or `degraded`; otherwise the conversation's focus zone. At most one
  `map_concepts` call per turn: only for the routes that use a zone, or to scope a typed lot number (equipment
  maps its own features);
- `features_text` (the redacted text) for `equipment`.
"""
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from functools import cache
from typing import Literal

from pydantic import BaseModel, ConfigDict

from modules.dalila_assistant import place_names
from modules.dalila_assistant.models import MAX_FOCUS_LOTS, RouteName
from modules.dalila_assistant.place_names import WORD as _WORD
from modules.dalila_assistant.place_names import normalize, variants as _variants  # noqa: F401 - re-exported
from modules.dalila_assistant.routes import find_land
from modules.dalila_assistant.routes.base import AssistantState, RouteCall
from modules.dalila_assistant.routes.place_fields import lot_number_key
from modules.dalila_conversation.contract import Lang
from modules.dalila_semantic import contract as dalila_semantic
from modules.dalila_tools import contract as tools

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
# a lot number as AFI writes it: digits, with at most one letter before or after (« 05 », « A1 », « 12B »)
_NUMBER = r"[a-z]?\d+[a-z]?\b(?!\s*(?:m2|m\b|ha\b|metres?|meters?|متر|م2))"
_LOT = re.compile(
    _LOT_KEYWORD + r"\s*(?:n°|no|n|nr|numero|number|#|رقم|r9am|ra9m)?\.?\s*"
    r"(" + _NUMBER + r"(?:\s*(?:,|et|and|und|ve|و|w|&|-)\s*" + _NUMBER + r")*)",
    re.UNICODE)
_NUMBER_TOKEN = re.compile(r"[a-z]?\d+[a-z]?", re.UNICODE)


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
        if route == "lot_facts" and any(lot_numbers(source) for source in sources):
            return route
        if route == "find_land" and any(_AREA.search(normalize(source)) for source in sources):
            return route
    return None


def lot_numbers(text: str) -> tuple[str, ...]:
    """AFI lot numbers named in the text, as typed (casefolded), in order, without duplicates, at most three.

    A number made only of zeros is not a lot. Two spellings of one number (« 5 », « 05 ») count once."""
    found: list[str] = []
    keys: set[str] = set()
    for match in _LOT.finditer(normalize(text)):
        for number in _NUMBER_TOKEN.findall(match.group(1)):
            key = lot_number_key(number)
            if not any(ch.isdigit() and ch != "0" for ch in key) or key in keys:
                continue
            keys.add(key)
            found.append(number)
    return tuple(found[:MAX_FOCUS_LOTS])


LotQuestionReason = Literal["need_zone", "ambiguous_lot", "unknown_lot", "unavailable"]

# code texts; {lot} is the lot number the visitor typed (never a database id)
LOT_QUESTION_TEXT: dict[LotQuestionReason, dict[Lang, str]] = {
    "need_zone": {
        "fr": "Dans quelle zone industrielle se trouve le lot {lot} ? Le même numéro peut exister dans plusieurs "
              "zones.",
        "ar": "في أي منطقة صناعية توجد القطعة {lot}؟ قد يوجد نفس الرقم في عدة مناطق.",
        "en": "Which industrial area is lot {lot} in? The same number can exist in several areas.",
        "de": "In welchem Industriegebiet liegt das Grundstück {lot}? Dieselbe Nummer kann es in mehreren Gebieten "
              "geben.",
        "tr": "{lot} numaralı parsel hangi sanayi bölgesinde? Aynı numara birkaç bölgede bulunabilir.",
    },
    "ambiguous_lot": {
        "fr": "Plusieurs lots portent le numéro {lot}, dans des zones différentes. De quelle zone parlez-vous ?",
        "ar": "توجد عدة قطع تحمل الرقم {lot} في مناطق مختلفة. عن أي منطقة تتحدث؟",
        "en": "Several lots carry the number {lot}, in different areas. Which area do you mean?",
        "de": "Mehrere Grundstücke tragen die Nummer {lot}, in verschiedenen Gebieten. Welches Gebiet meinen Sie?",
        "tr": "{lot} numarası farklı bölgelerde birkaç parselde var. Hangi bölgeyi kastediyorsunuz?",
    },
    "unknown_lot": {
        "fr": "Je ne trouve pas de lot numéro {lot} dans cette zone. Vérifiez le numéro ou la zone.",
        "ar": "لم أجد قطعة رقم {lot} في هذه المنطقة. تحقق من الرقم أو من المنطقة.",
        "en": "I cannot find a lot number {lot} in this area. Please check the number or the area.",
        "de": "Ich finde kein Grundstück mit der Nummer {lot} in diesem Gebiet. Prüfen Sie Nummer oder Gebiet.",
        "tr": "Bu bölgede {lot} numaralı parsel bulamadım. Numarayı veya bölgeyi kontrol edin.",
    },
    "unavailable": {
        "fr": "Les données des lots ne sont pas disponibles pour le moment. Réessayez un peu plus tard.",
        "ar": "معطيات القطع غير متوفرة حاليا. أعد المحاولة بعد قليل.",
        "en": "Lot data is not available right now. Please try again a little later.",
        "de": "Die Grundstücksdaten sind gerade nicht verfügbar. Bitte versuchen Sie es etwas später erneut.",
        "tr": "Parsel verileri şu anda kullanılamıyor. Lütfen biraz sonra tekrar deneyin.",
    },
}


class LotQuestion(BaseModel):
    """A typed lot number that code cannot map to one lot: the turn asks the visitor instead of running a route.

    `outcome` is the reply's outcome; `code_text` is the reply text in each language. No database id inside."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    route: RouteName
    reason: LotQuestionReason
    number: str
    outcome: Literal["needs_input", "unavailable"]
    code_text: dict[Lang, str]
    zone_code: int | None = None


def _question(route: RouteName, reason: LotQuestionReason, number: str, zone: int | None) -> LotQuestion:
    shown = number.upper()
    return LotQuestion(route=route, reason=reason, number=shown,
                       outcome="unavailable" if reason == "unavailable" else "needs_input",
                       code_text={lang: text.format(lot=shown) for lang, text in LOT_QUESTION_TEXT[reason].items()},
                       zone_code=zone)


class _Unavailable(Exception):
    pass


def _zone_matches(zone: int, key: str) -> list[int]:
    """Database ids of the lots of one zone whose AFI number is `key`; none for an unknown zone."""
    try:
        lots = tools.zone_lots(zone_code=zone).lots
    except tools.SubjectNotFound:
        return []
    except (tools.DataNotImported, tools.DataChanged, tools.ConfigError):
        raise _Unavailable from None
    return [lot.lot_id for lot in lots if lot.lot_number is not None and lot_number_key(lot.lot_number) == key]


def _listed_matches(state: AssistantState, key: str) -> list[int]:
    """Database ids of the listed (ranked) lots whose AFI number is `key`."""
    found = []
    for lot_id in state.listed_lot_ids:
        try:
            facts = tools.lot_sheet(lot_id=lot_id).lot
        except tools.SubjectNotFound:
            continue
        except (tools.DataNotImported, tools.DataChanged, tools.ConfigError):
            raise _Unavailable from None
        if facts.lot_number is not None and lot_number_key(facts.lot_number) == key:
            found.append(lot_id)
    return found


def lots_for(numbers: tuple[str, ...], named_zone: int | None, state: AssistantState,
             route: RouteName) -> tuple[int, ...] | LotQuestion:
    """The database ids of typed AFI lot numbers, in order, or the question to ask.

    With a zone named in the question, the number is looked up in that zone only (absent: `unknown_lot`). Otherwise
    it is looked up among the listed lots and in the focus zone: one lot is the answer, several lots in different
    zones ask for the zone (`ambiguous_lot`), none asks for the zone (`need_zone`). A data failure is `unavailable`."""
    ids: list[int] = []
    for number in numbers:
        key = lot_number_key(number)
        try:
            if named_zone is not None:
                found = list(dict.fromkeys(_zone_matches(named_zone, key)))
                if not found:
                    return _question(route, "unknown_lot", number, named_zone)
            else:
                found = _listed_matches(state, key)
                if state.focus_zone_code is not None:
                    found += _zone_matches(state.focus_zone_code, key)
                found = list(dict.fromkeys(found))
                if not found:
                    return _question(route, "need_zone", number, None)
        except _Unavailable:
            return _question(route, "unavailable", number, named_zone)
        if len(found) > 1:
            return _question(route, "ambiguous_lot", number, named_zone)
        if found[0] not in ids:
            ids.append(found[0])
    return tuple(ids[:MAX_FOCUS_LOTS])


# the ontology mapping may call a decision model: a visitor never waits longer than this for it
MAP_TIMEOUT_S = 3.0
_mapper = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dalila-map")


def named_zone(text: str) -> int | None:
    """The first mapped concept carrying a zone code (one `map_concepts` call, at most `MAP_TIMEOUT_S`), or None.

    A mapping that is slow, unavailable or failing names no zone: the turn goes on with the zone found by code."""
    try:
        mapping = _mapper.submit(dalila_semantic.map_concepts, text).result(timeout=MAP_TIMEOUT_S)
    except FutureTimeout:
        return None
    except dalila_semantic.SemanticError:
        return None
    if mapping.status in ("ok", "degraded"):
        for concept in mapping.matched:
            if concept.zone_code is not None:
                return concept.zone_code
    return None


ZoneQuestionReason = Literal["choose_zone", "no_zone"]

ZONE_QUESTION_TEXT: dict[ZoneQuestionReason, dict[Lang, str]] = {
    "choose_zone": {
        "fr": "Il y a plusieurs zones à {place}. Laquelle vous intéresse ?",
        "ar": "توجد عدة مناطق في {place}. أيّها تهمّكم؟",
        "en": "There are several zones in {place}. Which one are you interested in?",
        "de": "Es gibt mehrere Gebiete in {place}. Welches interessiert Sie?",
        "tr": "{place} içinde birkaç bölge var. Hangisi ilginizi çekiyor?",
    },
    "no_zone": {
        "fr": "Je ne trouve aucune zone avec des lots à {place}. Lancez la recherche guidée pour voir les "
              "autres gouvernorats.",
        "ar": "لم أجد أي منطقة بها قطع في {place}. ابدأوا البحث الموجّه لرؤية الولايات الأخرى.",
        "en": "I cannot find any zone with lots in {place}. Start the guided search to see the other governorates.",
        "de": "Ich finde kein Gebiet mit Grundstücken in {place}. Starten Sie die geführte Suche für die anderen "
              "Gouvernorate.",
        "tr": "{place} içinde arsası olan bir bölge bulamadım. Diğer vilayetler için rehberli aramayı başlatın.",
    },
}


class ZoneQuestion(BaseModel):
    """A governorate named where a zone is expected, with several zones or none: the turn asks instead of running
    a route. `zones` are the governorate's zones (the buttons); no database id is in any text."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    route: RouteName
    reason: ZoneQuestionReason
    outcome: Literal["needs_input"] = "needs_input"
    code_text: dict[Lang, str]
    zones: tuple[place_names.ZoneName, ...] = ()


def _zone_question(route: RouteName, place: place_names.PlaceMatch) -> ZoneQuestion:
    reason: ZoneQuestionReason = "choose_zone" if place.zones else "no_zone"
    texts = {lang: text.format(place=place_names.governorate_label(place, lang) or text)
             for lang, text in ZONE_QUESTION_TEXT[reason].items()}
    return ZoneQuestion(route=route, reason=reason, code_text=texts, zones=place.zones)


def zone_named(text: str, arabic_text: str | None, route: RouteName) -> int | ZoneQuestion | None:
    """The zone the visitor named: the ontology's first (one `map_concepts` call), else the zone or governorate
    name found by code (`place_names`). A governorate gives its zone when it has exactly one, else the question."""
    mapped = named_zone(text)
    if mapped is not None:
        return mapped
    place = place_names.find(text, arabic_text)
    if place is None:
        return None
    if place.kind == "zone" or len(place.zones) == 1:
        return place.zones[0].code
    return _zone_question(route, place)


def classify(text: str, arabic_text: str | None, state: AssistantState,
             choice: str | None) -> RouteCall | LotQuestion | ZoneQuestion | Literal["uncertain"]:
    """The route and parameters for one turn, from code alone; "uncertain" when no family matched.

    Typed lot numbers become database ids in `RouteCall.lot_ids`; when they cannot, the `LotQuestion` is the turn's
    answer (needs_input, or unavailable on a data failure). A governorate named where a zone is expected, with
    several zones or none, is a `ZoneQuestion`."""
    if choice is not None:
        return RouteCall(route="guided_choice", zone_code=state.focus_zone_code)
    if not text or not text.strip():
        return "uncertain"
    route = family_of(text, arabic_text)
    if state.guided_step is not None and state.guided_step not in find_land.FINISHED_STEPS \
            and route in (None, "find_land"):
        # a guided step is waiting: what was typed answers it (« 1000 », « Kasserine », a button's own text)
        return RouteCall(route="find_land", query=text, zone_code=state.focus_zone_code)
    if route is None:
        return "uncertain"
    numbers = lot_numbers(text) or (lot_numbers(arabic_text) if arabic_text else ())
    named = zone_named(text, arabic_text, route) if route in ZONE_ROUTES or numbers else None
    if isinstance(named, ZoneQuestion):
        return named
    zone = (named if named is not None else state.focus_zone_code) if route in ZONE_ROUTES else state.focus_zone_code
    lots: tuple[int, ...] = ()
    if numbers:
        found = lots_for(numbers, named, state, route)
        if isinstance(found, LotQuestion):
            return found
        lots = found
    return RouteCall(route=route, zone_code=zone, lot_ids=lots, query=text,
                     features_text=text if route == "equipment" else None)
