"""The formal notice from the execution analysis (#165): the internal eligibility gate with its boundaries, and the
draft built from the labelled sample contracts. Figures are worked out by code and asserted numerically."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from modules.proc_drafts import contract as drafts
from modules.proc_execution import analysis as analyser
from modules.proc_execution import contract, formal_notice
from modules.proc_execution import service as execution_service
from modules.proc_execution.contract import (
    AnalysisInput, AnalysisRejected, ContractNotFound, DeliveryRejected, formal_notice_eligibility,
)

AS_OF = date(2026, 11, 27)


@pytest.fixture(autouse=True)
def stores():
    for reset in (drafts.reset_memory_store_for_tests, execution_service._reset_memory_store):
        reset()
    yield
    for reset in (drafts.reset_memory_store_for_tests, execution_service._reset_memory_store):
        reset()


def gate(progress: str, time: str, *, delivered: bool = False):
    result = contract.analyse(AnalysisInput(physical_progress=Decimal(progress), time_consumed=Decimal(time)))
    return result, formal_notice_eligibility(result, delivered=delivered)


# ---- the rule, at its boundaries ----------------------------------------------------------------------------------
def test_gap_10_watch_not_late_refused():
    result, g = gate("55", "65")
    assert (result.status, g.allowed) == ("watch", False)
    assert "pas de mise en demeure" in g.reason


def test_gap_10_1_significant_allowed_not_recommended():
    result, g = gate("54.9", "65")
    assert (result.status, g.allowed, g.recommended) == ("significant_delay", True, False)


def test_gap_25_jury_case_allowed_not_recommended():
    result, g = gate("40", "65")
    assert (result.status, g.allowed, g.recommended) == ("significant_delay", True, False)


def test_gap_25_1_critical_allowed_and_recommended():
    result, g = gate("39.9", "65")
    assert (result.status, g.allowed, g.recommended) == ("critical", True, True)


def test_progress_zero_time_positive_critical_allowed():
    result, g = gate("0", "1")
    assert (result.status, g.allowed, g.recommended) == ("critical", True, True)


def test_time_100_progress_below_100_late_allowed():
    result, g = gate("99", "100")
    assert (result.contractual_late, g.allowed) == (True, True)
    assert "délai contractuel dépassé" in g.reason


def test_on_track_refused():
    result, g = gate("65", "65")
    assert (result.status, result.gap_points, g.allowed) == ("on_track", Decimal("0.0"), False)


def test_progress_100_refused():
    result, g = gate("100", "80")
    assert (result.status, g.allowed) == ("on_track", False)


def test_delivered_refused_even_if_critical():
    result, g = gate("10", "90", delivered=True)
    assert (result.status, g.allowed) == ("critical", False)
    assert "courrier de pénalités" in g.reason


def test_rule_is_labelled_internal():
    assert gate("40", "65")[1].rule_kind == "interne"


# ---- the draft from the sample contracts ------------------------------------------------------------------------
def make(ref: str, as_of: date = AS_OF):
    return contract.formal_notice(ref, created_by="u-officer", as_of=as_of)


def test_s05_letter_figures():
    d = make("S-05")
    f = d.fields
    assert (d.kind, d.status, d.label) == ("formal_notice", "pending", "projet à valider")
    assert f["projected_delay_days"] == 116 and f["status"] == "critical" and f["recommended"] is True
    assert Decimal(f["exposure"]["penalty"]) == Decimal("4750.000") and f["exposure"]["capped"] is True
    assert (f["sample"], f["contract_ref"], f["supplier"]) == (True, "S-05", "Titulaire du marché S-05")
    assert f["tender_label"] == "AO exemple 5"
    assert "(simulé)" in d.title and "116 jours" in d.title
    assert d.calculation.name == "execution_analysis" and d.calculation.output["status"] == "critical"
    assert d.created_by == "u-officer"


def test_s04_letter_figures():
    f = make("S-04").fields
    assert f["projected_delay_days"] == 79 and f["contractual_late"] is True and f["recommended"] is True
    assert Decimal(f["exposure"]["penalty"]) == Decimal("125000.000") and f["exposure"]["capped"] is True


def test_s06_letter_figures():
    f = make("S-06").fields
    assert (f["status"], f["contractual_late"], f["projected_delay_days"], f["recommended"]) == (
        "watch", True, 18, True)
    assert Decimal(f["exposure"]["penalty"]) == Decimal("13680.000") and f["exposure"]["capped"] is False


@pytest.mark.parametrize("ref", ["S-01", "S-02", "S-03"])
def test_delivered_contracts_refused(ref):
    with pytest.raises(DeliveryRejected, match="courrier de pénalités"):
        make(ref)
    assert drafts.list_drafts() == []


def test_unknown_contract_refused():
    with pytest.raises(ContractNotFound):
        make("S-99")


def test_contract_without_progress_is_a_question_not_a_letter(monkeypatch):
    c = execution_service.list_contracts()[4].model_copy(update={"physical_progress": None})
    monkeypatch.setattr(execution_service, "list_contracts", lambda *a, **k: [c])
    with pytest.raises(AnalysisRejected):
        make(c.ref)


def test_an_eligible_looking_but_on_track_contract_is_refused(monkeypatch):
    # S-05 with 100 days gone of 184 and 90 % done: on track, so no letter
    c = next(c for c in execution_service.list_contracts() if c.ref == "S-05")
    monkeypatch.setattr(execution_service, "list_contracts",
                        lambda *a, **k: [c.model_copy(update={"physical_progress": Decimal("90")})])
    with pytest.raises(DeliveryRejected, match="pas de mise en demeure"):
        make("S-05")
    assert drafts.list_drafts() == []


def test_same_facts_same_draft_new_date_new_draft():
    first = make("S-05")
    assert make("S-05").id == first.id and len(drafts.list_drafts()) == 1
    next_day = make("S-05", AS_OF + timedelta(days=1))
    assert next_day.id != first.id and next_day.target != first.target
    assert next_day.fields["as_of"] == "2026-11-28" and first.fields["as_of"] == "2026-11-27"
    assert next_day.fields["time_consumed"] != first.fields["time_consumed"]
    assert first.target.startswith("contract:S-05:2026-11-27:") and len(drafts.list_drafts()) == 2


def test_wording_edits_do_not_change_the_target():
    first = make("S-05")
    drafts.edit_draft(first.id, {"subject": "Autre objet"}, drafts.Actor(id="u1", name="Responsable achats"))
    assert make("S-05").id == first.id


def test_fields_match_analysis_exactly():
    a = analyser.analyse_contract("S-04", AS_OF).model_dump(mode="json")
    f = make("S-04").fields
    for key in formal_notice.FACT_KEYS:
        assert f[key] == a[key], key
    assert f["recommended"] == any(r["code"] == "formal_notice" for r in a["recommendations"])


def test_nothing_is_recomputed_and_no_model_is_called():
    source = Path(formal_notice.__file__).read_text(encoding="utf-8")
    assert "inference" not in source and "late_penalty(" not in source
