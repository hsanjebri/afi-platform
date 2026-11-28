"""Rule confirmation rows and their store: idempotence, ordering, concurrency, field validation."""
from __future__ import annotations

import threading
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from modules.proc_rules import confirmations
from modules.proc_rules.confirmations import RuleConfirmation

FP = "a" * 64
AT = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


def row(**over) -> RuleConfirmation:
    base = dict(rule_id="rule_one", fingerprint=FP, text_id="texte-invente", article="12", version="v1",
                confirmed_by="Personne Inventee", confirmed_at=AT)
    base.update(over)
    return RuleConfirmation(**base)


def test_add_is_idempotent_for_the_same_person():
    s = confirmations.store()
    first = s.add(row())
    again = s.add(row(confirmed_at=datetime(2026, 2, 1, tzinfo=UTC)))
    assert first.id == 1
    assert again == first
    assert len(s.list()) == 1


def test_two_people_give_two_rows():
    s = confirmations.store()
    a = s.add(row(confirmed_by="Personne Une"))
    b = s.add(row(confirmed_by="Personne Deux"))
    assert (a.id, b.id) == (1, 2)
    assert len(s.list("rule_one")) == 2


def test_list_is_ordered_and_filters_by_rule():
    s = confirmations.store()
    s.add(row(rule_id="rule_one"))
    s.add(row(rule_id="rule_two"))
    s.add(row(rule_id="rule_one", version="v2"))
    assert [r.id for r in s.list()] == [1, 2, 3]
    assert [r.id for r in s.list("rule_one")] == [1, 3]
    assert s.list("absent") == []


def test_store_is_a_singleton_until_reset():
    assert confirmations.store() is confirmations.store()
    first = confirmations.store()
    first.add(row())
    confirmations._reset_memory_store()
    assert confirmations.store() is not first
    assert confirmations.store().list() == []


def test_concurrent_adds_keep_distinct_ids():
    s = confirmations.store()
    n = 20
    barrier = threading.Barrier(n)
    out: list[RuleConfirmation] = []

    def work(i: int) -> None:
        barrier.wait()
        out.append(s.add(row(confirmed_by=f"Personne {i:02d}")))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r.id for r in out) == list(range(1, n + 1))
    assert [r.id for r in s.list()] == list(range(1, n + 1))


def test_concurrent_adds_of_the_same_key_give_one_row():
    s = confirmations.store()
    barrier = threading.Barrier(8)
    out: list[RuleConfirmation] = []

    def work() -> None:
        barrier.wait()
        out.append(s.add(row()))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {r.id for r in out} == {1}
    assert len(s.list()) == 1


@pytest.mark.parametrize("over", [
    {"confirmed_by": ""},
    {"confirmed_by": "   "},
    {"confirmed_by": " a "},
    {"confirmed_by": "x" * 121},
    {"confirmed_at": datetime(2026, 1, 5, 9, 0)},
    {"text_id": "Texte"},
    {"text_id": "-texte"},
    {"version": "V1"},
    {"version": ".1"},
    {"fingerprint": "A" * 64},
    {"fingerprint": "a" * 63},
    {"rule_id": "Rule-One"},
    {"rule_id": ""},
    {"article": ""},
    {"article": "x" * 33},
])
def test_model_rejects_bad_fields(over):
    with pytest.raises(ValidationError):
        row(**over)


def test_model_strips_the_person_and_is_frozen():
    c = row(confirmed_by="  Personne Inventee  ")
    assert c.confirmed_by == "Personne Inventee"
    with pytest.raises(ValidationError):
        c.confirmed_by = "Autre Personne"
