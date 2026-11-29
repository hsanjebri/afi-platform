"""dalila_assistant scope: is a question about Dalila (land, zones, lots, investing), plainly off topic, or unsure.

Pure code, no model. The order is fixed: a Dalila anchor wins, then an off-topic pattern, else uncertain.
Words match whole, after NFKC, casefold and Arabic normalisation; an Arabic word also matches without its
article or a one-letter prefix (و ب ف ل ك). Multi-word entries match consecutive words.
"""
import re
import unicodedata
from collections.abc import Iterable
from typing import Literal

from modules.dalila_conversation.contract import Lang
from modules.language import contract as language

ScopeVerdict = Literal["in_scope", "off_topic", "uncertain"]

# Dalila anchors: land, zones, lots, area, activity, investing, equipment, study, incentives, AFI.
_ANCHORS: dict[str, tuple[str, ...]] = {
    "fr": ("zone", "zones", "lot", "lots", "terrain", "terrains", "parcelle", "parcelles", "surface", "surfaces",
           "superficie", "m2", "hectare", "hectares", "activité", "activités", "activite", "activites",
           "investir", "investissement", "investissements", "investisseur", "investisseurs", "usine", "usines",
           "industriel", "industrielle", "industriels", "industrielles", "foncier", "foncière", "lotissement",
           "aménagement", "amenagement", "implanter", "implantation", "équipement", "équipements", "equipement",
           "equipements", "incitation", "incitations", "avantages", "subvention", "subventions", "afi",
           "dalila", "entrepôt", "entrepot", "atelier", "projet", "étude"),
    "en": ("zone", "zones", "lot", "lots", "land", "plot", "plots", "parcel", "parcels", "area", "areas", "site",
           "sites", "sqm", "m2", "hectare", "hectares", "activity", "activities", "invest", "investing",
           "investment", "investor", "factory", "industrial", "industry", "estate", "equipment", "incentive",
           "incentives", "warehouse", "afi", "dalila"),
    "de": ("zone", "grundstück", "grundstücke", "gelände", "fläche", "flächen", "parzelle", "gewerbegebiet",
           "industriegebiet", "investieren", "investition", "investor", "tätigkeit", "aktivität", "fabrik",
           "ausstattung", "quadratmeter", "förderung", "lager"),
    "tr": ("bölge", "bölgesi", "bölgeler", "arsa", "arazi", "parsel", "alan", "yatırım", "yatırımcı", "faaliyet",
           "fabrika", "sanayi", "tesis", "metrekare", "teşvik", "depo"),
    "ar": ("منطقة", "مناطق", "قطعة", "قطع", "أرض", "أراضي", "أراض", "مساحة", "متر", "هكتار", "نشاط", "أنشطة",
           "استثمار", "استثمر", "مستثمر", "مصنع", "صناعي", "صناعية", "صناعة", "مقسم", "مقاسم", "تجهيزات",
           "تجهيز", "حوافز", "امتيازات", "دراسة", "وكالة", "عقار"),
    "derja": ("بلاصة", "بلايص", "تران", "زونة", "زون", "لوت", "مشروع", "نستثمر", "معمل", "فابريكة", "مساحة"),
    "arabizi": ("blasa", "blassa", "blayes", "trane", "ard", "ar9", "9et3a", "9ta3", "mantka", "mantqa",
                "mintqa", "mantaqa", "mena6e9", "msa7a", "mesa7a", "mitr", "nesthmer", "nestathmer", "istithmar",
                "isti4mar", "mostathmir", "ma3mel", "mochrou3", "machrou3", "mašrou3", "nachat", "nacha6",
                "tajhizat", "zouna"),
}

# Plainly off topic: weather, cooking, sport, poems and songs, jokes, films, politics, arithmetic.
_OFF_TOPIC: dict[str, tuple[str, ...]] = {
    "fr": ("météo", "meteo", "quel temps", "pluie", "pleuvoir", "pleut", "recette", "recettes", "cuisiner",
           "cuisine", "football", "foot", "match", "poème", "poeme", "poésie", "poesie", "chanson", "blague",
           "film", "musique", "horoscope", "politique", "élection", "élections", "calcule", "combien font"),
    "en": ("weather", "rain", "forecast", "recipe", "recipes", "cook", "cooking", "football", "soccer", "match",
           "poem", "poetry", "song", "joke", "movie", "music", "horoscope", "politics", "election", "calculate"),
    "de": ("wetter", "regen", "rezept", "kochen", "fußball", "spiel", "gedicht", "lied", "witz", "film", "musik",
           "politik", "wahl"),
    "tr": ("hava durumu", "hava nasıl", "yağmur", "tarif", "yemek", "futbol", "maç", "şiir", "şarkı", "fıkra",
           "film", "müzik", "siyaset", "seçim"),
    "ar": ("طقس", "مطر", "أمطار", "وصفة", "طبخ", "أطبخ", "كرة القدم", "مباراة", "قصيدة", "شعر", "نكتة", "أغنية",
           "فيلم", "سياسة", "انتخابات", "احسب"),
    "derja": ("شتا", "ماكلة", "نطيب", "طبيخ", "كسكسي", "ماتش", "كورة", "اكتبلي", "غناية"),
    "arabizi": ("ta9s", "ta9es", "taqs", "mtar", "chta", "makla", "ma9la", "n6ayeb", "ntayeb", "tayeb", "kosksi",
                "kouskousi", "couscous", "kora", "chi3r", "nokta", "oghnia", "ghneya", "aktebli"),
}

_ARITHMETIC = re.compile(r"\d\s*[+*/×÷=^]\s*\d")
_WORD = re.compile(r"[^\W_]+")
_ARABIC_LETTER = re.compile(r"[؀-ۿ]")
_ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ب", "ف", "ل", "ك")

REFUSAL: dict[Lang, str] = {
    "fr": "Désolée, je ne peux répondre qu'aux questions sur les zones, les terrains et l'investissement de "
          "l'AFI. Je peux vous aider à trouver un terrain, présenter une zone ou un lot, ou expliquer quelles "
          "activités sont possibles.",
    "ar": "عذرًا، لا أستطيع الإجابة إلا عن الأسئلة المتعلقة بمناطق الوكالة العقارية الصناعية وأراضيها "
          "والاستثمار فيها. يمكنني مساعدتك في إيجاد قطعة أرض، أو تقديم منطقة أو قطعة، أو شرح الأنشطة الممكنة.",
    "en": "Sorry, I can only answer questions about AFI's zones, land and investing. I can help you find a plot, "
          "describe a zone or a lot, or explain which activities are allowed.",
    "de": "Entschuldigung, ich beantworte nur Fragen zu den Zonen, Grundstücken und Investitionen der AFI. Ich "
          "kann Ihnen helfen, ein Grundstück zu finden, eine Zone oder eine Parzelle vorzustellen oder zu "
          "erklären, welche Tätigkeiten möglich sind.",
    "tr": "Üzgünüm, yalnızca AFI'nin bölgeleri, arsaları ve yatırım hakkındaki sorulara yanıt verebilirim. Bir "
          "arsa bulmanıza, bir bölgeyi veya parseli tanıtmaya ya da hangi faaliyetlerin mümkün olduğunu "
          "açıklamaya yardımcı olabilirim.",
}


def _fold(text: str) -> str:
    return language.normalize_arabic(unicodedata.normalize("NFKC", text).casefold())


def _words(text: str) -> list[str]:
    return _WORD.findall(_fold(text))


def _variants(word: str) -> set[str]:
    """The word, and for Arabic the word without its article or a one-letter prefix."""
    found = {word}
    if _ARABIC_LETTER.match(word):
        for prefix in _ARABIC_PREFIXES:
            if word.startswith(prefix) and len(word) - len(prefix) >= 2:
                found.add(word[len(prefix):])
    return found


def _compile(table: dict[str, tuple[str, ...]]) -> tuple[frozenset[str], tuple[tuple[str, ...], ...]]:
    singles: set[str] = set()
    phrases: set[tuple[str, ...]] = set()
    for entries in table.values():
        for entry in entries:
            words = tuple(_words(entry))
            if len(words) == 1:
                singles.add(words[0])
            elif words:
                phrases.add(words)
    return frozenset(singles), tuple(sorted(phrases))


_ANCHOR_WORDS, _ANCHOR_PHRASES = _compile(_ANCHORS)
_OFF_TOPIC_WORDS, _OFF_TOPIC_PHRASES = _compile(_OFF_TOPIC)


def _matches(words: list[str], singles: frozenset[str], phrases: Iterable[tuple[str, ...]]) -> bool:
    if any(_variants(word) & singles for word in words):
        return True
    for phrase in phrases:
        size = len(phrase)
        for start in range(len(words) - size + 1):
            window = words[start:start + size]
            if all(phrase[i] in _variants(window[i]) for i in range(size)):
                return True
    return False


def classify(text: str, arabic_text: str | None = None) -> ScopeVerdict:
    """`in_scope` when a Dalila anchor is present, else `off_topic` on an off-topic pattern, else `uncertain`."""
    texts = [t for t in (text, arabic_text) if t]
    word_lists = [_words(t) for t in texts]
    if any(_matches(words, _ANCHOR_WORDS, _ANCHOR_PHRASES) for words in word_lists):
        return "in_scope"
    if any(_matches(words, _OFF_TOPIC_WORDS, _OFF_TOPIC_PHRASES) for words in word_lists):
        return "off_topic"
    if any(_ARITHMETIC.search(unicodedata.normalize("NFKC", t)) for t in texts):
        return "off_topic"
    return "uncertain"
