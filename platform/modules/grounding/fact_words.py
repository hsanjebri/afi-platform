"""Word classes for the source check: months, date words, article keywords.

Data plus one function. Words are stored after the same normalisation that is applied to the text, so a piece
is compared through `normalise_latin` (Latin script) or `normalise_arabic` and the repeated proclitic stripping of
`numerals.arabic_candidates` (Arabic script).
"""

from modules.grounding import numerals

MONTH = "month"
DATE_WORD = "date_word"
ARTICLE = "article"
NUMBER_SIGN = "number_sign"

_LATIN_MONTHS = (
    "janvier janv fevrier fev fevr mars avril avr mai juin juillet juil aout septembre sept octobre oct novembre nov "
    "decembre dec "
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep "
    "janfi fivri fifri afril jwan jwilia out"
).split()
_ARABIC_MONTHS = (
    "جانفي فيفري مارس أفريل ماي جوان جويلية أوت سبتمبر أكتوبر نوفمبر ديسمبر "
    "يناير فبراير أبريل مايو يونيو يوليو أغسطس "
    "شباط آذار نيسان أيار حزيران تموز آب أيلول تشرين كانون"
).split()
_LATIN_DATE_WORDS = (
    "lundi mardi mercredi jeudi vendredi samedi dimanche "
    "monday tuesday wednesday thursday friday saturday sunday "
    "tnin tlata talata thletha arbaa arbea khamis jemaa jomaa sebt ahad "
    "hier demain avant apres aujourd hui yesterday tomorrow today lbareh ghodwa lyoum"
).split()
_ARABIC_DATE_WORDS = "الاثنين الإثنين الثلاثاء الأربعاء الخميس الجمعة السبت الأحد أمس البارحة غدا غدوة اليوم".split()
_LATIN_ARTICLES = "article articles art alinea alineas fasl lfasl".split()
_ARABIC_ARTICLES = "فصل فصول ماده مواد فقره مادة فقرة".split()

NUMBER_SIGNS = frozenset({"n°", "no", "nº", "رقم", "عدد"})


def _build(latin: list[str], arabic: list[str]) -> frozenset[str]:
    return frozenset(numerals.normalise_latin(w) for w in latin) | frozenset(
        numerals.normalise_arabic(w) for w in arabic
    )


_CLASSES = (
    (MONTH, _build(_LATIN_MONTHS, _ARABIC_MONTHS)),
    (DATE_WORD, _build(_LATIN_DATE_WORDS, _ARABIC_DATE_WORDS)),
    (ARTICLE, _build(_LATIN_ARTICLES, _ARABIC_ARTICLES)),
)


def word_class(piece: str) -> str | None:
    """`month`, `date_word`, `article` or None for one word piece (letters and marks only)."""
    if numerals.is_arabic_script(piece):
        candidates = numerals.arabic_candidates(piece)[0]
    else:
        candidates = {numerals.normalise_latin(piece)}
    for name, words in _CLASSES:
        if candidates & words:
            return name
    return None


def is_number_sign(chunk: str) -> bool:
    """`n°`, `no`, `nº`, `رقم`, `عدد` as a whole chunk."""
    return chunk.casefold() in NUMBER_SIGNS or numerals.normalise_latin(chunk) in NUMBER_SIGNS
