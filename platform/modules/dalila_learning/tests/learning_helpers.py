"""Shared fixtures of the learning tests: evidence goes in through the real `capture`, never by insertion."""
import string
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from modules.dalila_learning import contract
from modules.dalila_learning.contract import (
    MappingScore,
    ProbeUnavailable,
    concept_for_zone,
)
from modules.dalila_ontology.contract import NAMESPACE, Concept, Label

TUNIS = ZoneInfo("Africa/Tunis")
DAY1 = datetime(2026, 11, 20, 10, 0, tzinfo=TUNIS)
DAY2 = DAY1 + timedelta(days=1)
TONIGHT = datetime(2026, 11, 29, 3, 15, tzinfo=TUNIS)


def typed(term: str, zone: int, conversation: str, when: datetime = DAY1) -> contract.CaptureResult:
    return contract.capture(term_raw=term, concept_iri=concept_for_zone(zone), conversation_id=conversation,
                            typed=True, now=when)


def feed(term: str, zone: int, conversations: int, *, dates: int = 2, prefix: str | None = None) -> None:
    """`conversations` distinct conversations for the term, spread over `dates` Tunis days."""
    prefix = prefix or f"{term}-{zone}"
    for index in range(conversations):
        result = typed(term, zone, f"{prefix}-{index}", DAY1 + timedelta(days=index % dates))
        assert result.stored, result.reason


# --- the ontology and the evaluator the night run needs ---------------------------------------------------------
def zone_concept(code: int, name: str, alt: tuple[str, ...] = ()) -> Concept:
    return Concept(iri=concept_for_zone(code), kind="individual", class_iri=NAMESPACE + "Zone",
                   pref_labels={"fr": name}, alt_labels=[Label(text=text, lang=None) for text in alt],
                   zone_code=code, tool_kind=None, service_category=None, amenity_ids=[])


def install_zones(monkeypatch: pytest.MonkeyPatch, zones: dict[int, str] | None = None) -> None:
    """The ontology the night run reads its concepts and labels from."""
    zones = zones if zones is not None else {3: "Lac Deux", 4: "Zone Bardo", 5: "Zone Sfax"}
    monkeypatch.setattr("modules.dalila_ontology.contract.concepts",
                        lambda: [zone_concept(code, name) for code, name in zones.items()])


class FakeProbe:
    """A probe that scores `total` items; `regress` makes the staged set cost one item."""

    def __init__(self, *, total: int = 3, regress: bool = False, baseline_error: Exception | None = None,
                 score_error: Exception | None = None, on_score=None, snapshot=None) -> None:
        self.total = total
        self.regress = regress
        self.baseline_error = baseline_error
        self.score_error = score_error
        self.on_score = on_score
        self.snapshot = snapshot if snapshot is not None else tuple((f"iri-{i}",) for i in range(total))
        self.baseline_calls = 0
        self.score_calls = 0
        self.runs: list[str] = []

    def baseline(self) -> MappingScore:
        self.baseline_calls += 1
        if self.baseline_error:
            raise self.baseline_error
        return MappingScore(unchanged=self.total, total=self.total, snapshot=self.snapshot)

    def score(self, snapshot, *, staged_run: str) -> MappingScore:
        self.score_calls += 1
        self.runs.append(staged_run)
        if self.on_score:
            self.on_score(staged_run)
        if self.score_error:
            raise self.score_error
        return MappingScore(unchanged=self.total - (1 if self.regress else 0), total=self.total)


def unavailable() -> ProbeUnavailable:
    return ProbeUnavailable()


LETTERS = string.ascii_lowercase


def candidate_terms(count: int, *, zone: int = 3, conversations: int = 5) -> list[str]:
    """`count` distinct clean terms, each fed with enough evidence to be proposed."""
    terms = [f"lieu{LETTERS[i]}" for i in range(count)]
    for term in terms:
        feed(term, zone, conversations)
    return terms


def night(probe, when: datetime = TONIGHT, on: date | None = None):
    from modules.dalila_learning.contract import run_night
    return run_night(evaluator=probe, now=when, on_date=on)
