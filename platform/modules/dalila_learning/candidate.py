"""Proposals: which terms the evidence supports as synonyms. Counts and thresholds in code; no model.

Filters, in this order: enough distinct conversations, enough distinct dates, one concept holding at least the
consistency share of the term's conversations (exact `Fraction` comparison, equality passes), no tie at the top,
the concept exists, no collision with a label or a published synonym, the term is not already known.
"""
from collections.abc import Collection, Mapping
from fractions import Fraction

from modules.dalila_learning.contract import TermCounts
from modules.dalila_learning.settings import DalilaLearningSettings
from modules.dalila_learning.store import Candidate


def propose(counts: Mapping[str, TermCounts], *, published: Mapping[str, str], live_labels: Mapping[str, str],
            settings: DalilaLearningSettings, known_concepts: Collection[str] | None = None,
            excluded: Collection[str] = ()) -> list[Candidate]:
    """Candidates sorted by `(conversations desc, term asc)`.

    `live_labels` maps every normalized label (preferred and alternative) to its concept; `published` maps every
    published synonym to its concept; `excluded` holds terms already staged, rejected, withdrawn or blocked.
    """
    found: list[Candidate] = []
    for term, c in counts.items():
        if c.conversations < settings.min_conversations or c.dates < settings.min_dates:
            continue
        ranked = sorted(c.per_concept.items(), key=lambda item: (-item[1], item[0]))
        best_iri, best = ranked[0]
        if len(ranked) > 1 and ranked[1][1] == best:
            continue   # a tie is ambiguous
        if Fraction(best, c.conversations) < settings.consistency:
            continue
        if known_concepts is not None and best_iri not in known_concepts:
            continue
        if term in live_labels or term in published or term in excluded:
            continue
        found.append(Candidate(term=term, concept_iri=best_iri, conversations=c.conversations, dates=c.dates))
    return sorted(found, key=lambda item: (-item.conversations, item.term))
