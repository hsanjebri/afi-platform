"""The phase 2 entry point: provenance labels, filters reaching the zone map only, the same as_of everywhere."""
from datetime import date
from decimal import Decimal

import pytest

from modules.insights import contract as insights
from modules.insights.contract import DashboardFilters
from modules.insights.tests.dashboard_helpers import lot, run_info, session_load
from modules.insights.tests.test_dashboard_committee_load import result
from modules.proc_contracts import contract as tenders
from modules.proc_execution import contract as execution
from modules.proc_or import contract as proc_or

AS_OF = date(2026, 11, 27)


@pytest.fixture
def sources(monkeypatch):
    lots = [lot(1, "opened", opening=-10, zone="Z1", governorate="تونس"),
            lot(2, "opened", opening=-10, zone="Z2", governorate="بنزرت")]
    monkeypatch.setattr(tenders, "list_tenders", lambda *a, **kw: lots)
    monkeypatch.setattr(proc_or, "schedule", lambda request: result([session_load("commission", 7, 5, 2)]))
    return lots


def test_filters_do_not_change_sample_charts(sources):
    plain = insights.rassed_phase_two(DashboardFilters(), True, AS_OF)
    filtered = insights.rassed_phase_two(DashboardFilters(zone="Z1"), True, AS_OF)
    assert filtered.penalties == plain.penalties
    assert filtered.budget == plain.budget
    assert filtered.committee_load == plain.committee_load
    assert [g.governorate for g in plain.zones.governorates] != [g.governorate for g in filtered.zones.governorates]
    assert filtered.zones.applied.lots_selected == 1


def test_basis_labels(sources):
    charts = insights.rassed_phase_two(DashboardFilters(), True, AS_OF)
    assert (charts.penalties.basis, charts.budget.basis, charts.committee_load.basis, charts.zones.basis) == (
        "sample", "sample", "simulated", "tracking")
    assert (charts.penalties.label, charts.budget.label, charts.committee_load.label) == ("simulé",) * 3
    assert not hasattr(charts.zones, "label")          # real tracking data is never labelled « simulé »
    assert charts.committee_load_status == "computed"


def test_figures_come_from_the_sample_contracts(sources):
    charts = insights.rassed_phase_two(DashboardFilters(), True, AS_OF)
    exposure = execution.exposure(AS_OF)
    assert charts.as_of == AS_OF and charts.penalties.as_of == AS_OF
    assert charts.penalties.contracts == exposure.contracts
    assert charts.penalties.late_contracts == exposure.late_contracts
    assert charts.penalties.capped_contracts == exposure.capped_contracts
    assert [bar.ref for bar in charts.penalties.bars] == [x.contract.ref for x in execution.penalty_lines(AS_OF)]
    contracts = execution.list_contracts()
    assert charts.budget.paid_total == sum((c.paid(AS_OF) for c in contracts), Decimal("0"))


def test_restricted_reader_gets_the_other_three_charts(sources, monkeypatch):
    def refuse(request):
        raise AssertionError("must not solve")
    monkeypatch.setattr(proc_or, "schedule", refuse)
    charts = insights.rassed_phase_two(DashboardFilters(), False, AS_OF)
    assert (charts.committee_load, charts.committee_load_status) == (None, "restricted")
    assert charts.penalties.bars and charts.zones.governorates


def test_bad_filter_raises_value_error(sources):
    with pytest.raises(ValueError):
        insights.rassed_phase_two(DashboardFilters(start="2026-13"), True, AS_OF)
    with pytest.raises(ValueError):
        insights.rassed_phase_two(DashboardFilters(start="2026-05", end="2026-01"), True, AS_OF)


def test_default_as_of_is_the_configured_today(sources, monkeypatch):
    from kernel.config import get_settings
    monkeypatch.setattr(get_settings(), "as_of", AS_OF)
    assert insights.rassed_phase_two(DashboardFilters(), False).as_of == AS_OF
