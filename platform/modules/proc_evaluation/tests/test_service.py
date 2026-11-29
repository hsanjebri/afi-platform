"""The reader service: lot lookup, clock, screening mapping, target. Everything is monkeypatched; no store is read."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from kernel.results import RuleResult
from modules.proc_evaluation import service
from modules.proc_evaluation.tests import helpers
from modules.proc_rules.contract import EvaluationScreening

TODAY = date(2026, 5, 1)


def _screening(**kw) -> EvaluationScreening:
    base = dict(rule_id="evaluation_screening", low_ratio=Decimal("0.80"), high_ratio=Decimal("1.20"),
                min_offers=3, kind="recommendation", status="to_confirm", article=None, version=None,
                flags=["to_confirm"])
    return EvaluationScreening(**{**base, **kw})


@pytest.fixture
def wired(monkeypatch):
    calls = {"target": []}
    monkeypatch.setattr(service.contracts, "list_tenders", lambda *a, **k: [helpers.lot()])
    monkeypatch.setattr(service.contracts, "list_entries", lambda lot_id=None: helpers.three("90000", "100000", "110000"))
    monkeypatch.setattr(service.rules, "evaluation_screening", lambda *a, **k: _screening())

    def target(*args, **kwargs):
        calls["target"].append(args)
        return RuleResult(rule_id="evaluation_target", value=None, formula="f", source="s", kind="internal", status="inactive", flags=["inactive"],
                          details={"evaluation_days": 20, "over_target": True})

    monkeypatch.setattr(service.rules, "evaluation_target", target)
    return calls


def test_unknown_lot_raises(wired):
    with pytest.raises(service.LotUnknown):
        service.evaluation_table("nope", TODAY)


def test_uses_settings_today_when_no_as_of(wired, monkeypatch):
    class Fixed:
        def today(self):
            return date(2026, 6, 15)

    monkeypatch.setattr(service, "get_settings", lambda: Fixed())
    assert service.evaluation_table("11").as_of == date(2026, 6, 15)
    assert service.evaluation_table("11", TODAY).as_of == TODAY


def test_screening_problem_propagates(wired, monkeypatch):
    def broken(*a, **k):
        raise ValueError("section invalide")

    monkeypatch.setattr(service.rules, "evaluation_screening", broken)
    with pytest.raises(ValueError):
        service.evaluation_table("11", TODAY)


def test_no_target_without_sent_for_evaluation(wired):
    table = service.evaluation_table("11", TODAY)
    assert wired["target"] == []
    assert "evaluation_over_target" not in [f.code for f in table.flags]


def test_target_is_asked_when_sent_for_evaluation(wired, monkeypatch):
    sent = helpers.lot().model_copy(update={"sent_for_evaluation": datetime(2026, 3, 20)})
    monkeypatch.setattr(service.contracts, "list_tenders", lambda *a, **k: [sent])
    table = service.evaluation_table("11", TODAY)
    assert len(wired["target"]) == 1
    over = next(f for f in table.flags if f.code == "evaluation_over_target")
    assert over.kind == "internal" and over.status == "inactive" and over.article is None


def test_screening_mapping_keeps_citation(wired, monkeypatch):
    monkeypatch.setattr(service.rules, "evaluation_screening",
                        lambda *a, **k: _screening(status="active", article="Art. 99", version="v1", flags=[]))
    entries = helpers.three("50000", "100000", "100000")
    monkeypatch.setattr(service.contracts, "list_entries", lambda lot_id=None: entries)
    table = service.evaluation_table("11", TODAY)
    flag = next(f for r in table.offers for f in r.flags if f.code == "abnormally_low_screen")
    assert (flag.rule_id, flag.status, flag.article, flag.version, flag.flags) == (
        "evaluation_screening", "active", "Art. 99", "v1", [])
    monkeypatch.setattr(service.rules, "evaluation_screening", lambda *a, **k: _screening())
    flag = next(f for r in service.evaluation_table("11", TODAY).offers for f in r.flags
                if f.code == "abnormally_low_screen")
    assert flag.article is None and flag.version is None and flag.flags == ["to_confirm"]
