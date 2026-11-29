"""Shared fixtures for the integrity tests: invented thresholds written to a temporary catalogue, invented lots,
plan lines and offers. Synthetic data only: no real name, no real amount."""
from datetime import date, datetime
from decimal import Decimal

import pytest
import yaml

from kernel.config import get_settings
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import (
    Bid,
    IntegrityRun,
    PlanItem,
    PlanLinkDecision,
)
from modules.proc_contracts.integrity import integrity_run
from modules.proc_contracts.tests.helpers import AS_OF, lot

INVENTED = {"works": {"min": 1000, "max": 5000}, "it_telecom_studies_and_supplies": {"min": 1000, "max": 5000},
            "other_supplies_and_services": {"min": 1000, "max": 5000}, "other_studies": {"min": 1000, "max": 5000}}
SPLIT, SINGLE, LOW = "integrity_split_purchase", "integrity_single_offer", "integrity_abnormally_low_offer"
WORKS = "أشغال"                 # makes purchase_kind read "works"
SUPERVISION = "مهمة إدارة"      # makes purchase_kind read "supervision"
SIMILAR = [f"{WORKS} alpha bravo charlie {i}" for i in (1, 2, 3)]
FAR = [f"{WORKS} abcd efgh ijkl mnop", f"{WORKS} qqqqqqqq rrrrrr ssss tttt uuuu vvvv wwww"]


@pytest.fixture(autouse=True)
def invented_thresholds(tmp_path, monkeypatch):
    data = yaml.safe_load(get_settings().rules_path.read_text(encoding="utf-8"))
    data["simplified_procedure_thresholds"]["categories"] = INVENTED
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(path))
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def line(n, obj, kdt=0.4, kind="consultation", month="2026-03"):
    return PlanItem(id=f"{kind}-{n}", n=n, kind=kind, object=obj, estimated_cost_kdt=kdt,
                    planned={"launch": month} if month else {})


def bid_on(lot_id, amount=None, ref="OFF-001") -> Bid:
    """A stored offer with an invented reference; amount in TND, None for an offer entered without a price."""
    return Bid(lot_id=lot_id, bidder_ref=ref, received_on=date(2026, 1, 1),
               amount_tnd=None if amount is None else Decimal(str(amount)), recorded_by="tester",
               recorded_at=datetime(2026, 1, 1), note=None)


def run(lots=(), plan=(), links=(), bids=()) -> tuple[IntegrityRun, InMemoryRepository]:
    repo = InMemoryRepository(list(lots), list(plan))
    for b in bids:
        repo.add_bid(b)
    for n, plan_n in links:
        repo.add_plan_link(PlanLinkDecision(n=n, plan_n=plan_n, decided_by="tester", decided_at=datetime(2026, 1, 1)))
    return integrity_run(AS_OF, repo), repo


def cov(result, rule_id):
    return next(c for c in result.coverage if c.rule_id == rule_id)


def tender(n, status="signed", amount=None, obj="synthetic purchase", index=None, **kw):
    amount_tnd = None if amount is None else float(amount)
    return lot(n, status, lot_index=index, opening=-100, nature="ordinary", amount_tnd=amount_tnd, object=obj,
               awardee=f"Invented Awardee {n}", **kw)


LOW_PLAN = [line(1, "plan line one", kdt=100, kind="tender")]     # estimate 100000 TND
