"""Dérivation d'un seuil de confiance à partir de réponses mesurées. Pur : aucun réseau, aucun modèle.

Une réponse est un couple (probabilité du choix, choix correct ?). Le seuil retenu est la plus petite
valeur observée dont les réponses acceptées (probabilité >= valeur, égalité acceptée) atteignent la
précision cible sur au moins `min_accepted` réponses. Le résultat est un calcul du code, jamais une
sortie de modèle ; aucune valeur ne répond à la cible : `None`, et l'appelant garde sa constante.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

TARGET_PRECISION = "0.90"  # to_confirm
MIN_ACCEPTED = 10


@dataclass(frozen=True)
class Sample:
    probability: float
    correct: bool

    def __post_init__(self) -> None:
        if isinstance(self.probability, bool) or not 0.0 <= self.probability <= 1.0:
            raise ValueError("la probabilité d'un échantillon doit être comprise entre 0 et 1")


@dataclass(frozen=True)
class Derived:
    value: float  # le seuil : p >= value est accepté
    accepted: int  # réponses acceptées à ce seuil
    correct: int  # dont correctes
    precision: float  # correct / accepted


def derive_threshold(
    samples: list[Sample],
    target: str | float = TARGET_PRECISION,
    min_accepted: int = MIN_ACCEPTED,
) -> Derived | None:
    """La plus petite valeur candidate qui tient la précision cible sur au moins `min_accepted` réponses."""
    wanted = Fraction(str(target))
    if not 0 < wanted <= 1:
        raise ValueError("la précision cible doit être comprise entre 0 (exclu) et 1")
    if min_accepted < 1:
        raise ValueError("min_accepted doit valoir au moins 1")
    # a probability of 0 can never be a threshold (the registry requires value > 0)
    for candidate in sorted({s.probability for s in samples if s.probability > 0.0}):
        accepted = [s for s in samples if s.probability >= candidate]
        if len(accepted) < min_accepted:
            return None  # larger candidates only accept fewer answers
        correct = sum(1 for s in accepted if s.correct)
        if Fraction(correct, len(accepted)) >= wanted:
            return Derived(value=candidate, accepted=len(accepted), correct=correct,
                           precision=correct / len(accepted))
    return None
