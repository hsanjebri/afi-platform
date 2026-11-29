"""Fixed vocabulary of "ask the data": function words, negations, places, steps and periods (fr and ar)."""
from modules.insights.ask_text import fold, term
from modules.insights.contract import StageStep


def _words(*texts: str) -> frozenset[str]:
    return frozenset(fold(t) for t in texts)


def _phrase(text: str) -> tuple[str, ...]:
    """A phrase kept as folded words, without removing a leading ال (for words that already carry it)."""
    return tuple(fold(text).split())


FUNCTION_WORDS_FR = _words(
    "combien", "de", "d", "des", "du", "le", "la", "les", "l", "y", "a", "t", "il", "est", "sont", "en",
    "au", "aux", "dans", "pour", "quel", "quelle", "quels", "quelles", "nombre", "et", "qui", "que",
)
FUNCTION_WORDS_AR = _words(
    "كم", "عدد", "هل", "هو", "هي", "في", "من", "على", "إلى", "التي", "الذي", "يوجد", "توجد", "هناك", "قداش",
)
FUNCTION_WORDS = FUNCTION_WORDS_FR | FUNCTION_WORDS_AR
# `ما` is a function word only as the first word of the question; anywhere else it is a negation.
FIRST_WORD_ONLY = fold("ما")

NEGATIONS_FR = _words("ne", "n", "pas", "sans", "sauf", "hors", "excepté", "non", "aucun", "aucune", "ni")
NEGATIONS_AR = _words("لا", "ليس", "ليست", "غير", "بدون", "عدا", "باستثناء", "سوى", "لم", "لن")
NEGATIONS = NEGATIONS_FR | NEGATIONS_AR
NEGATION_NOT_FIRST = fold("ما")

NOOP_PHRASES: tuple[tuple[str, ...], ...] = (
    _phrase("ce jour"), _phrase("aujourd hui"), _phrase("actuellement"), _phrase("حاليا"), _phrase("الان"),
)

ZONE_KEYWORDS = (term("zone"), term("منطقة"))
GOVERNORATE_KEYWORDS = (term("gouvernorat"), term("wilaya"), term("ولاية"))
NEUTRAL_PLACE_KEYWORDS = (term("region"), term("ville"))
# A leftover directly after one of these is read as an unknown place.
PLACE_WORDS = _words("a", "au", "aux", "dans", "gouvernorat", "region", "wilaya", "ville", "zone", "في", "ولاية", "منطقة")
# Attached place prefixes (ب, في): a leftover written with one of them is read as an unknown place too.
PLACE_PREFIXES = ("في", "ب")

STEP_PHRASES: dict[StageStep, tuple[tuple[str, ...], ...]] = {
    "published": tuple(term(t) for t in ("publie", "publies", "publiee", "publiees", "publication", "منشور", "منشورة")),
    "opened": tuple(term(t) for t in (
        "ouverture", "ouverture plis", "ouverture offres", "فتح", "فتح عروض", "فتح اظرفة")),
    "under_evaluation": tuple(term(t) for t in (
        "evaluation", "cours evaluation", "تقييم", "قيد تقييم", "مرحلة تقييم")),
    "evaluated": tuple(term(t) for t in (
        "evalue", "evalues", "evaluee", "evaluees", "apres evaluation", "rapport evaluation", "بعد تقييم")),
    "at_commission": tuple(term(t) for t in ("commission", "لجنة", "لدى لجنة")),
    "approved_waiting_signature": tuple(term(t) for t in (
        "attente signature", "انتظار امضاء", "انتظار توقيع")),
}

_FR_MONTHS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre",
              "novembre", "decembre")
_AR_MONTHS = (
    ("جانفي", "يناير"), ("فيفري", "فبراير"), ("مارس",), ("افريل", "ابريل"), ("ماي", "مايو"), ("جوان", "يونيو"),
    ("جويلية", "يوليو"), ("اوت", "اغسطس"), ("سبتمبر",), ("اكتوبر",), ("نوفمبر",), ("ديسمبر",),
)
# month number -> folded names, without ال
MONTHS: dict[int, tuple[str, ...]] = {
    i + 1: tuple(dict.fromkeys((fold(_FR_MONTHS[i]), *(fold(a) for a in _AR_MONTHS[i])))) for i in range(12)
}
PERIOD_THIS_YEAR = (term("cette annee"), term("هذه سنة"))
PERIOD_THIS_MONTH = (term("ce mois"), term("هذا شهر"))
