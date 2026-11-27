"""Métriques d'évaluation : exactitude, comparaison stricte, citations, taux d'erreur de mots."""

from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any

from app.evaluation.normalize import fact_present, facts_exact, normalize_text  # noqa: F401  (re-export)

_ARTICLE_WORDS = {normalize_text(w) for w in ("article", "art", "الفصل", "فصل", "عدد")}


def strict_equal(a: Any, b: Any) -> bool:
    """Égalité exacte : même type à chaque niveau (un booléen n'est jamais un entier)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def accuracy(outcomes: Sequence[bool]) -> Fraction | None:
    """Part de réussites, ou None pour une suite vide."""
    if len(outcomes) == 0:
        return None
    return Fraction(sum(1 for o in outcomes if o), len(outcomes))


def article_key(s: str) -> str:
    """Numéro d'article sans le mot « article », « art », « الفصل », « فصل » ou « عدد »."""
    tokens = normalize_text(s).split()
    while tokens and tokens[0] in _ARTICLE_WORDS:
        tokens.pop(0)
    return " ".join(tokens)


def citation_match(
    expected_text_id: str,
    expected_article: str,
    expected_version: str | None,
    citations: Sequence[Any],
) -> bool:
    """Seule la première citation compte : texte, article et, si attendue, version."""
    if not citations:
        return False
    first = citations[0]
    if first.text_id is None or normalize_text(first.text_id) == "":
        return False
    if normalize_text(first.text_id) != normalize_text(expected_text_id):
        return False
    if article_key(first.article) != article_key(expected_article):
        return False
    if expected_version is not None:
        if first.version is None:
            return False
        if normalize_text(first.version) != normalize_text(expected_version):
            return False
    return True


def word_edits(ref: str, hyp: str) -> tuple[int, int]:
    """Distance de Levenshtein au niveau des mots : (modifications, mots de référence)."""
    r = normalize_text(ref).split()
    h = normalize_text(hyp).split()
    previous = list(range(len(h) + 1))
    for i, rw in enumerate(r, start=1):
        current = [i]
        for j, hw in enumerate(h, start=1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (rw != hw))
            )
        previous = current
    return previous[len(h)], len(r)


def word_error_rate(pairs: Iterable[tuple[str, str]]) -> Fraction | None:
    """Taux d'erreur de mots du corpus : somme des modifications sur somme des mots de référence."""
    items = list(pairs)
    if not items:
        return None
    edits = words = 0
    for ref, hyp in items:
        e, n = word_edits(ref, hyp)
        edits += e
        words += n
    if words == 0:
        raise ValueError("aucun mot de référence")
    return Fraction(edits, words)


def format_percent(x: Fraction | None) -> str:
    """Pourcentage à une décimale, arrondi à la demi-unité supérieure, virgule française."""
    if x is None:
        return "—"
    tenths = (x * 1000 + Fraction(1, 2)).__floor__()
    return f"{tenths // 10},{tenths % 10} %"


def canonical(v: Any) -> Any:
    """Forme canonique comparable : dates ISO, Decimal en chaîne ; un flottant est refusé."""
    if isinstance(v, float):
        raise TypeError("flottant refusé")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, Fraction):
        return f"{v.numerator}/{v.denominator}"
    if isinstance(v, dict):
        return {k: canonical(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [canonical(x) for x in v]
    return v
