"""Out-of-scope guard shared by both Rassed assistants (briefing DG and legal).

``classify`` is a pure function: no I/O, no model, no database.  It returns
one of three values:

* ``"off_topic"``  — the question is clearly outside the domain; the caller
  must return the fixed refusal text immediately, without calling any tool,
  routing model, or draft function.
* ``"in_scope"``   — a business anchor is present; the caller must continue
  normally even if the question also contains a word that would otherwise
  look off-topic (e.g. "calcule la pénalité").
* ``"uncertain"``  — the code cannot decide; pass the question to the
  routing model as usual.

Order of evaluation
-------------------
1. Business anchors are checked *first*.  A single anchor makes the result
   ``in_scope`` unconditionally, so "calcule la pénalité pour 10 jours"
   is never refused.
2. Off-topic patterns are checked second, on the original text
   (not on the masked/converted version).  A match gives ``off_topic``.
3. Everything else is ``uncertain``.

The ``refusal_text`` function returns the fixed, polite refusal in the
language of the question (fr / ar / aeb → Arabic text / en).  The text
names the actual domain and proposes two in-scope example questions.
It never contains a digit or a vague quantifier, so
``grounding_problems(text, []) == []`` for every variant.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Literal

ScopeResult = Literal["off_topic", "in_scope", "uncertain"]

# ---------------------------------------------------------------------------
# Business anchors — if any of these are found the question is in-scope.
# Every word is normalised to lower-case Latin / stripped of diacritics before
# matching, so "Marché", "marché" and the Arabic forms each have one entry.
# Arabic anchors are matched on the raw (NFC-normalised) question.
# ---------------------------------------------------------------------------

# Latin / French anchors (lower-case, no diacritics after _norm())
_LATIN_ANCHORS: frozenset[str] = frozenset({
    # core domain nouns
    "marche", "marches", "marché", "marchés",
    "lot", "lots",
    "offre", "offres",
    "appel", "ao",
    "dossier",
    "contrat", "contrats",
    "titulaire",
    # deadlines and rule references
    "j120", "j60", "j90",
    "penalite", "penalites", "pénalité", "pénalités",
    "retard", "retards",
    "delai", "delais", "délai", "délais",
    "echeance", "echeances", "échéance", "échéances",
    "article",
    "decret", "décret",
    "reglementation", "réglementation",
    # financial / procurement
    "dinar", "dinars",
    "commission",
    "alerte", "alertes",
    "risque", "risques",
    "evaluation", "évaluation",
    "adjudicataire",
    "soumissionnaire",
    "bulletin",
    # explicit computation verbs tied to the domain
    "penaliser", "pénaliser",
    # AFI-specific shorthand
    "afi",
})

# Arabic anchors (matched as substrings after NFC normalisation, right-to-left)
_ARABIC_ANCHORS: frozenset[str] = frozenset({
    "صفقة",
    "صفقات",
    "الصفقة",
    "الصفقات",
    "أقساط",
    "قسط",
    "عرض",
    "عروض",
    "مناقصة",
    "تنبيه",
    "تنبيهات",
    "تأخير",
    "خطر",
    "مخاطر",
    "تقييم",
    "لجنة",
    "مادة",         # "article"
    "مرسوم",        # "decree"
    "دينار",
    "دنانير",
    "غرامة",        # "penalty"
    "غرامات",
    "أجل",          # "deadline"
    "آجال",
    "تنفيذ",
    "عقد",
    "عقود",
    "تلزيم",
    "متلزم",
    "مؤشر",
})

# ---------------------------------------------------------------------------
# Off-topic patterns — checked only when no anchor matched.
# Each regex is applied to the full (NFC-normalised) question, case-insensitive.
# ---------------------------------------------------------------------------

_OT_PATTERNS: list[re.Pattern[str]] = [p for p in (re.compile(pat, re.IGNORECASE | re.UNICODE) for pat in [
    # Equations / algebra: "2x + 5", "x² = 4", "résoudre", "solve", "équation", "calculer (sans ancre)"
    r"\b(?:résoudre|resoudre|solve|équation|equation|algebra)\b",
    r"\b[a-z]\s*[\+\-\*/=]\s*\d",   # variable followed by operator and digit: "x + 5"
    r"\d\s*[\+\-\*/]\s*[a-z]\b",    # digit followed by operator and variable: "5 + x"
    # Weather (Latin)
    r"\b(?:météo|meteo|weather|température|temperature|pluie|soleil|vent|nuageux|forecast|prévision météo)\b",
    # Recipes / food (not "marché" context) — Latin
    r"\b(?:recette|recipe|ingrédient|ingredient|cuisiner|cuire|mijoter|couscous|tajine|brik|harissa|chorba)\b",
    # Poetry / creative writing — Latin
    r"\b(?:poème|poeme|poem|poésie|poesie|poetry|haïku|haiku|sonnet|rime|rimes|chanson|lyr[iy]cs?)\b",
    # Sport / match results — Latin
    r"\b(?:score|résultat\s+(?:du\s+)?match|match\s+nul|but\s+de|football|foot\b|soccer|rugby|tennis|basket|classement\s+(?:ligue|championnat))\b",
    # General translation requests (not AFI texts)
    r"\b(?:traduire|translate|traduction|translation)\b(?!.*(?:march|صفقة|afi))",
    # General writing/creative tasks
    r"\b(?:rédige[rz]?\s+(?:un\s+)?(?:email|courriel|lettre|message|poème|histoire|essai|cv|biographie)|write\s+(?:a\s+)?(?:poem|story|essay|email|letter|song))\b",
    # Maths homework unrelated to domain
    r"\b(?:pgcd|ppcm|factoriel|factorial|intégrale|integrale|dérivée|derivee|matrice|vecteur)\b",
    # General knowledge / trivia
    r"\b(?:capitale\s+de|capital\s+of|president\s+de|president\s+of|population\s+de|population\s+of)\b",
    # Arabic-script off-topic patterns
    r"(?:طقس|الطقس|حالة الجو|توقعات الطقس|درجة الحرارة|الأمطار|الرياح)",   # weather
    r"(?:وصفة|وصفات|طريقة تحضير|مقادير|كسكسي|كسكس|بريك|حريسة|شربة|طاجين)",  # recipes
    r"(?:قصيدة|قصائد|شعر|أغنية|أغاني|أنشودة|زجل)",                           # poetry/song
    r"(?:نتيجة المباراة|نتائج المباريات|كرة القدم|مباراة|هدف|أهداف|البطولة)", # sport
    r"(?:معادلة|معادلات|حل المعادلة|جبر|تفاضل|تكامل|مصفوفة|متجه)",           # maths
    r"(?:عاصمة|رئيس الدولة|عدد السكان)",                                      # trivia
])]

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _norm(text: str) -> str:
    """NFC + lower-case + strip combining diacritics (Latin only, leaves Arabic untouched)."""
    text = unicodedata.normalize("NFC", text).lower()
    # strip Latin combining marks only (keep Arabic harakat and tashdid as-is)
    result = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat == "Mn" and unicodedata.name(ch, "").startswith(("COMBINING LATIN", "COMBINING CEDILLA",
                                                                  "COMBINING TILDE", "COMBINING ACUTE",
                                                                  "COMBINING GRAVE", "COMBINING CIRCUMFLEX")):
            continue
        result.append(ch)
    return "".join(result)


def _has_latin_anchor(norm_text: str) -> bool:
    # Word-boundary split on the normalised text
    words = set(re.findall(r"[a-z0-9]+", norm_text))
    return bool(words & _LATIN_ANCHORS)


def _has_arabic_anchor(text: str) -> bool:
    for anchor in _ARABIC_ANCHORS:
        if anchor in text:
            return True
    return False


def _is_off_topic(text: str) -> bool:
    for pat in _OT_PATTERNS:
        if pat.search(text):
            return True
    return False


def classify(question: str | None) -> ScopeResult:
    """Classify *question* without any I/O.

    ``None`` or blank → ``"uncertain"`` (let the routing model handle it).
    """
    if not question or not question.strip():
        return "uncertain"
    nfc = unicodedata.normalize("NFC", question)
    norm = _norm(nfc)
    # 1. Business anchors win over any off-topic signal
    if _has_latin_anchor(norm) or _has_arabic_anchor(nfc):
        return "in_scope"
    # 2. Clear off-topic pattern
    if _is_off_topic(nfc):
        return "off_topic"
    return "uncertain"


# ---------------------------------------------------------------------------
# Refusal texts  (fr / ar / aeb / en)
# aeb shares the Arabic text; callers use refusal_text(reply_language).
# Every variant is digit-free so grounding_problems(text, []) == [].
# ---------------------------------------------------------------------------

#: Fixed polite refusal for the briefing DG assistant.
BRIEFING_OUT_OF_SCOPE: dict[str, str] = {
    "fr": (
        "Cette question est en dehors du périmètre de cet assistant. "
        "Je suis dédié au suivi des marchés publics de l'AFI : "
        "situation des marchés, délais réglementaires, pénalités de retard, alertes et synthèse pour le Directeur Général. "
        "Vous pouvez par exemple me demander : "
        "« Quels marchés sont à risque ? » ou "
        "« Quelle est la situation du marché en cours d'évaluation ? »"
    ),
    "ar": (
        "هذا السؤال خارج نطاق هذا المساعد. "
        "أنا مخصص لمتابعة صفقات الوكالة الوطنية للتجهيز : "
        "وضعية الصفقات، الآجال التنظيمية، غرامات التأخير، التنبيهات وتقارير المدير العام. "
        "يمكنكم مثلاً أن تسألوني : "
        "« ما هي الصفقات المعرضة للخطر؟ » أو "
        "« ما هي وضعية الصفقة قيد التقييم؟ »"
    ),
    "en": (
        "This question is outside the scope of this assistant. "
        "I am dedicated to AFI public procurement monitoring: "
        "tender status, regulatory deadlines, late-payment penalties, alerts and briefings for the Director General. "
        "You could ask me, for example: "
        "'Which tenders are at risk?' or "
        "'What is the status of the tender currently under evaluation?'"
    ),
}
# aeb (Tunisian) reuses the Arabic text
BRIEFING_OUT_OF_SCOPE["aeb"] = BRIEFING_OUT_OF_SCOPE["ar"]

#: Fixed polite refusal for the legal assistant.
LEGAL_OUT_OF_SCOPE: dict[str, str] = {
    "fr": (
        "Cette question est en dehors du périmètre de cet assistant. "
        "Je suis dédié à la réglementation des marchés publics de l'AFI : "
        "articles du décret, délais légaux, procédures d'ouverture des plis et de contrôle. "
        "Vous pouvez par exemple me demander : "
        "« Quel article fixe le délai de dépôt des offres ? » ou "
        "« Quel délai s'applique à la commission d'ouverture des plis ? »"
    ),
    "ar": (
        "هذا السؤال خارج نطاق هذا المساعد. "
        "أنا مخصص لأحكام تنظيم الصفقات العمومية للوكالة الوطنية للتجهيز : "
        "مواد المرسوم، الآجال القانونية، إجراءات فتح الأظرفة والمراقبة. "
        "يمكنكم مثلاً أن تسألوني : "
        "« ما هي المادة التي تحدد أجل إيداع العروض؟ » أو "
        "« ما هو الأجل المحدد للجنة فتح الأظرفة؟ »"
    ),
    "en": (
        "This question is outside the scope of this assistant. "
        "I am dedicated to AFI public procurement regulations: "
        "decree articles, legal deadlines, tender-opening and control procedures. "
        "You could ask me, for example: "
        "'Which article sets the deadline for submitting bids?' or "
        "'What deadline applies to the tender-opening commission?'"
    ),
}
LEGAL_OUT_OF_SCOPE["aeb"] = LEGAL_OUT_OF_SCOPE["ar"]


def briefing_refusal(reply_language: str) -> str:
    """The polite refusal text for the briefing DG assistant in *reply_language*.

    Falls back to French for any unknown language code.
    """
    return BRIEFING_OUT_OF_SCOPE.get(reply_language, BRIEFING_OUT_OF_SCOPE["fr"])


def legal_refusal(reply_language: str) -> str:
    """The polite refusal text for the legal assistant in *reply_language*.

    Falls back to French for any unknown language code.
    """
    return LEGAL_OUT_OF_SCOPE.get(reply_language, LEGAL_OUT_OF_SCOPE["fr"])
