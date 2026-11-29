"""Contract nature and category, from the tender's classification or the question's fixed fr/ar lexicons."""
import re
from typing import Literal

from pydantic import BaseModel

from modules.proc_legal_assistant.models import Category, Nature
from modules.proc_legal_assistant.texts import normalise


# arabizi proclitics: el (the), l, w (and), b (with), bel, lel; written glued or spaced
_LATIN_PREFIX = r"(?:(?:bel|lel|el|l|w|b)\s?)?"


def _lexicon(*patterns: str, arabizi: tuple[str, ...] = ()) -> re.Pattern[str]:
    """Whole words, with the Arabic one-letter prefixes and the definite article allowed.

    `arabizi` words (Tunisian in Latin letters, digits for some letters) also take the Latin proclitics."""
    body = "|".join(normalise(p) for p in patterns)
    latin = f"|{_LATIN_PREFIX}(?:{'|'.join(normalise(p) for p in arabizi)})" if arabizi else ""
    return re.compile(rf"(?<!\w)(?:(?:وال|بال|لل|ال|و|ب|ل)?(?:{body}){latin})(?!\w)")


_NATURES: dict[Nature, re.Pattern[str]] = {
    "works": _lexicon("travaux", "works", "أشغال", arabizi=("achghal", "ashghal", "a4ghal")),
    "supplies": _lexicon("fournitures?", "acquisitions?", "acquerir", "acquiert", "acquerons", "acheter", "achete",
                         "achats?", "purchas\\w*", "buy(?:ing)?", "supplies", "supply", "goods", "تزويد", "اقتناء",
                         "شراء", "اشتراء", "نشري", "نشتري",
                         arabizi=("tazwid", "tazwed", "i9tina", "e9tina", "iqtina", "eqtina")),
    # "service" alone names an organisational unit ("service des marchés"): only unambiguous forms count
    "services": _lexicon("prestations?", "marché de services?", r"services d(?:e|u|es)(?!\w)", r"services d'\w+", "خدمات",
                       arabizi=("khadamet", "khadamat", "5adamet", "5adamat")),
    "studies": _lexicon("études?", "studies", "study", "consultancy", "consulting", "دراسة", "دراسات",
                      arabizi=("dirasa", "dirasat", "derasa", "drasa", "dirasset", "drasset")),
}
# the bare plural names the services nature only in a confidently English question ("les services concernés" is French)
_ENGLISH_SERVICES = _lexicon("services")
# goods nouns name the supplies nature only when no other nature is named: "maintenance des ordinateurs" is a
# service, "travaux d'équipement" is works
_GOODS = _lexicon("ordinateurs?", r"matériels? informatiques?", "équipements?", "computers?", "laptops?",
                  "تجهيزات?", "معدات", "حواسيب", "حاسوبا?", "كمبيوترات?", "كمبيوتر")
# the purchasing unit ("service des achats") names an organisational unit, not a nature
_PURCHASING_UNIT = re.compile(r"(?<!\w)services? (?:des|du|de) achats?(?!\w)")
_NON_IT = _lexicon("non informatiques?", "hors informatique", r"non[- ]it", r"non[- ]computer", "غير إعلامية",
                    arabizi=("(?:mouch|moch|mech|ghir|8ir) (?:i3lamia|e3lamia|i3lamiya|informatique)",))
_IT = _lexicon("informatiques?", r"télécom\w*", "logiciels?", "computers?", "software", "information technology", "ict",
               "ordinateurs?", "pc", "pcs", r"postes? de travail", "serveurs?", "imprimantes?", "laptops?",
               "إعلامية", "اتصالات", "حواسيب", "حاسوبا?", "كمبيوترات?", "كمبيوتر",
               arabizi=("i3lamia", "e3lamia", "i3lamiya", "ittisalat", "itisalet"))

_TENDER_KINDS: dict[str, Nature] = {"works": "works", "study": "studies"}


class NatureResult(BaseModel):
    nature: Nature | None = None
    category: Category | None = None
    source: Literal["tender", "question", "conversation", "unknown"] = "unknown"
    question_nature: Nature | None = None
    tender_nature: Nature | None = None


def detect_nature(question: str, *, english: bool = False) -> Nature | None:
    """The one nature the question names; None when it names none or several.

    `english` (a confidently English question) also lets the bare plural "services" name the services nature."""
    text = _PURCHASING_UNIT.sub(" ", normalise(question))
    found = [nature for nature, pattern in _NATURES.items() if pattern.search(text)]
    if english and "services" not in found and _ENGLISH_SERVICES.search(text):
        found.append("services")
    if not found and _GOODS.search(text):
        found.append("supplies")
    return found[0] if len(found) == 1 else None


def detect_it(question: str) -> bool | None:
    """True for an IT or telecom marker, False for a non-IT marker, None for none or both."""
    text = normalise(question)
    non_it = bool(_NON_IT.search(text))
    it = bool(_IT.search(_NON_IT.sub(" ", text)))
    if non_it == it:
        return None
    return it


def nature_of_tender_kind(kind: str | None) -> Nature | None:
    """The tracking sheet's kind as a nature; supplies and services share one kind there, so they stay unknown."""
    return _TENDER_KINDS.get(kind or "")


def category_of(nature: Nature | None, it: bool | None) -> Category | None:
    """The article 50 category; supplies and studies need an IT or non-IT marker."""
    if nature == "works":
        return "works"
    if nature == "services":
        return "other_supplies_and_services"
    if nature in ("supplies", "studies") and it is not None:
        if nature == "supplies":
            return "it_telecom_studies_and_supplies" if it else "other_supplies_and_services"
        return "it_telecom_studies_and_supplies" if it else "other_studies"
    return None


def resolve(question: str, tender_kind: str | None = None, *, english: bool = False) -> NatureResult:
    """The tender's nature wins over the question's; a disagreement shows in both fields."""
    question_nature = detect_nature(question, english=english)
    tender_nature = nature_of_tender_kind(tender_kind)
    nature = tender_nature or question_nature
    source: Literal["tender", "question", "conversation", "unknown"] = (
        "tender" if tender_nature else "question" if question_nature else "unknown")
    return NatureResult(nature=nature, category=category_of(nature, detect_it(question)), source=source,
                        question_nature=question_nature, tender_nature=tender_nature)
