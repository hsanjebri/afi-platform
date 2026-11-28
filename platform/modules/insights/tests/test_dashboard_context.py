import sys
from datetime import date
from types import SimpleNamespace

import pytest

from modules.insights import dashboard, dashboard_context
from modules.insights.contract import UNSET, DashboardFilters
from modules.insights.dashboard_context import (
    eligible_for_risk, filter_options, is_dated, launch_month, load_context, parse_month, select_lots,
    validate_filters,
)
from modules.insights.tests.dashboard_helpers import AS_OF, at, context, lot, run_info
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import PlanMatchReport
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import CriticalPathResult, LotRiskStep, LotRiskStepBatch, ORSettings


def f(**kw) -> DashboardFilters:
    return DashboardFilters(**kw)


def ids(lots) -> list[str]:
    return [x.id for x in lots]


# ---- validation -------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["2026-13", "2026-00", "26-01", "2026-1", "2026-01-01", "", "abcd-01"])
def test_month_format_rejected(bad):
    with pytest.raises(ValueError, match="Mois invalide"):
        validate_filters(f(start=bad))
    with pytest.raises(ValueError):
        validate_filters(f(end=bad))


def test_parse_month():
    assert parse_month("2026-03") == (2026, 3)


def test_start_after_end_rejected():
    with pytest.raises(ValueError, match="inversée"):
        validate_filters(f(start="2026-06", end="2026-05"))
    validate_filters(f(start="2026-06", end="2026-06"))


def test_span_of_36_months_accepted_and_37_rejected():
    validate_filters(f(start="2026-01", end="2028-12"))
    with pytest.raises(ValueError, match="36 mois"):
        validate_filters(f(start="2026-01", end="2029-01"))


def test_value_longer_than_100_characters_rejected():
    for name in ("zone", "procedure", "directorate"):
        with pytest.raises(ValueError, match="trop long"):
            validate_filters(f(**{name: "x" * 101}))
    validate_filters(f(zone="x" * 100))


# ---- launch month and period ------------------------------------------------------------------

def test_launch_month_fallback_order():
    both = lot(1, tuneps_insertion=-100, opening=-10, plan_month=-200)
    assert launch_month(both) == (at(-100).year, at(-100).month)
    no_tuneps = lot(2, opening=-10, plan_month=-200)
    assert launch_month(no_tuneps) == (at(-10).year, at(-10).month)
    only_plan = lot(3, plan_month=-200)
    assert launch_month(only_plan) == (at(-200).year, at(-200).month)
    assert launch_month(lot(4)) is None


def month_lots():
    return [
        lot(1, tuneps_insertion=-300),   # 2026-01
        lot(2, tuneps_insertion=-285),   # 2026-02
        lot(3, tuneps_insertion=-250),   # 2026-03
        lot(4),                          # no launch date
    ]


def test_boundary_months_are_inclusive():
    lots = month_lots()
    assert {launch_month(x) for x in lots[:3]} == {(2026, 1), (2026, 2), (2026, 3)}
    selected, _ = select_lots(lots, f(start="2026-02", end="2026-02"))
    assert ids(selected) == ["2"]
    selected, _ = select_lots(lots, f(start="2026-01", end="2026-03"))
    assert ids(selected) == ["1", "2", "3"]


def test_open_ended_period_bounds():
    lots = month_lots()
    assert ids(select_lots(lots, f(start="2026-02"))[0]) == ["2", "3"]
    assert ids(select_lots(lots, f(end="2026-02"))[0]) == ["1", "2"]


def test_undated_lots_kept_without_bounds_and_counted_with_one():
    lots = month_lots()
    selected, excluded = select_lots(lots, f())
    assert ids(selected) == ["1", "2", "3", "4"] and excluded == 0
    selected, excluded = select_lots(lots, f(start="2026-01"))
    assert "4" not in ids(selected) and excluded == 1
    selected, excluded = select_lots(lots, f(end="2026-12"))
    assert "4" not in ids(selected) and excluded == 1


# ---- field filters ----------------------------------------------------------------------------

def field_lots():
    return [
        lot(1, zone="North", directorate="D1", nature="ordinary"),
        lot(2, zone="South", directorate="D1", nature="simplified"),
        lot(3, zone="North", directorate=None, nature=None),
        lot(4),
    ]


def test_each_filter_alone():
    lots = field_lots()
    assert ids(select_lots(lots, f(zone="North"))[0]) == ["1", "3"]
    assert ids(select_lots(lots, f(directorate="D1"))[0]) == ["1", "2"]
    assert ids(select_lots(lots, f(procedure="simplified"))[0]) == ["2"]


def test_filters_combine_with_and():
    lots = field_lots()
    assert ids(select_lots(lots, f(zone="North", directorate="D1"))[0]) == ["1"]
    assert ids(select_lots(lots, f(zone="North", procedure="simplified"))[0]) == []
    assert ids(select_lots(lots, f(zone="North", directorate=UNSET))[0]) == ["3"]


def test_unset_matches_empty_fields():
    lots = field_lots()
    assert ids(select_lots(lots, f(zone=UNSET))[0]) == ["4"]
    assert ids(select_lots(lots, f(directorate=UNSET))[0]) == ["3", "4"]
    assert ids(select_lots(lots, f(procedure=UNSET))[0]) == ["3", "4"]


def test_unknown_value_selects_nothing_without_error():
    lots = field_lots()
    validate_filters(f(zone="Atlantis"))
    assert select_lots(lots, f(zone="Atlantis")) == ([], 0)


def test_options_counted_before_filtering_with_unset_last():
    lots = field_lots()
    options = filter_options(lots)
    assert [(o.value, o.count) for o in options.zones] == [("North", 2), ("South", 1), (UNSET, 1)]
    assert [(o.value, o.count) for o in options.directorates] == [("D1", 2), (UNSET, 2)]
    assert [(o.value, o.count) for o in options.procedures] == [
        ("ordinary", 1), ("simplified", 1), (UNSET, 2)]
    # the context keeps options over all lots whatever the filter selects
    ctx = context(lots, filters=f(zone="South"))
    assert ids(ctx.lots) == ["2"]
    assert filter_options(ctx.all_lots) == options


def test_options_without_unset_have_no_unset_entry():
    options = filter_options([lot(1, zone="North"), lot(2, zone="South")])
    assert [o.value for o in options.zones] == ["North", "South"]


# ---- eligibility ------------------------------------------------------------------------------

def test_is_dated_needs_opening_and_j120():
    assert is_dated(lot(1, opening=-10))
    assert not is_dated(lot(2))
    assert not is_dated(lot(3, opening=-10, blank=("j120",)))
    assert not is_dated(lot(4, opening=-10, blank=("opening",)))


def test_eligible_for_risk_rules():
    assert eligible_for_risk(lot(1, "opened", opening=-10), AS_OF)
    assert not eligible_for_risk(lot(2, "signed", opening=-10), AS_OF)
    assert not eligible_for_risk(lot(3, "opened"), AS_OF)
    assert not eligible_for_risk(lot(4, "opened", opening=-122), AS_OF)       # j120 yesterday
    assert eligible_for_risk(lot(5, "opened", opening=-121), AS_OF)           # j120 today: not expired


# ---- loader -----------------------------------------------------------------------------------

def fake_sources(monkeypatch, lots, calls):
    def counted(name, value):
        def fn(*a, **kw):
            calls.setdefault(name, []).append((a, kw))
            return value
        return fn

    monkeypatch.setattr(contracts, "list_tenders", counted("list_tenders", lots))
    monkeypatch.setattr(contracts, "list_plan", counted("list_plan", []))
    monkeypatch.setattr(contracts, "match_plan", counted(
        "match_plan", PlanMatchReport(tenders=[], unmatched_plan_lines=[], consultations_excluded=0, to_decide=0)))
    monkeypatch.setattr(contracts, "list_alerts", counted("list_alerts", []))

    def risks_and_steps(lot_ids, settings=None, lots=None, as_of=None):
        calls.setdefault("lot_risks_and_steps", []).append(((list(lot_ids), settings), {"lots": lots, "as_of": as_of}))
        return LotRiskStepBatch(lots=[], failed=[], run_info=run_info())

    monkeypatch.setattr(proc_or, "lot_risks_and_steps", risks_and_steps)


def test_loader_calls_each_source_once(monkeypatch):
    calls: dict = {}
    fake_sources(monkeypatch, [lot(1, "opened", opening=-10)], calls)
    ctx = load_context(f(), include_risk=True)
    assert {k: len(v) for k, v in calls.items()} == {
        "list_tenders": 1, "list_plan": 1, "match_plan": 1, "list_alerts": 1, "lot_risks_and_steps": 1}
    assert calls["list_alerts"][0][1] == {"as_of": ctx.as_of}
    assert calls["lot_risks_and_steps"][0][1]["as_of"] == ctx.as_of
    assert ctx.as_of == AS_OF
    assert ctx.run_info is not None


def test_loader_uses_explicit_as_of(monkeypatch):
    calls: dict = {}
    fake_sources(monkeypatch, [], calls)
    other = date(2026, 5, 1)
    ctx = load_context(f(), include_risk=True, as_of=other)
    assert ctx.as_of == other
    assert calls["list_alerts"][0][1] == {"as_of": other}
    assert calls["lot_risks_and_steps"][0][1]["as_of"] == other


def test_only_dated_lots_are_simulated(monkeypatch):
    calls: dict = {}
    lots = [
        lot(1, "opened", opening=-10, zone="North"),        # simulated
        lot(2, "opened", zone="North"),                     # undated open lot
        lot(3, "opened", opening=-130, zone="North"),       # expired
        lot(4, "opened", opening=-10, zone="South"),        # not selected
        lot(5, "signed", opening=-10, zone="North"),        # not a timeline status
    ]
    fake_sources(monkeypatch, lots, calls)
    ctx = load_context(f(zone="North"), include_risk=True)
    (passed_ids, settings), kwargs = calls["lot_risks_and_steps"][0]
    assert passed_ids == ["1"]
    assert [x.id for x in kwargs["lots"]] == ["1", "2", "3", "4", "5"]    # the whole portfolio
    assert settings.n_runs == 10_000 and settings.seed == 42
    assert ids(ctx.lots) == ["1", "2", "3", "5"]


def test_restricted_load_does_not_simulate(monkeypatch):
    calls: dict = {}
    fake_sources(monkeypatch, [lot(1, "opened", opening=-10)], calls)
    ctx = load_context(f(), include_risk=False)
    assert "lot_risks_and_steps" not in calls
    assert ctx.risks == {} and ctx.risk_failures == {} and ctx.run_info is None


def test_loader_collects_risks_and_failures(monkeypatch):
    calls: dict = {}
    lots = [lot(1, "opened", opening=-10), lot(2, "opened", opening=-11)]
    fake_sources(monkeypatch, lots, calls)

    from modules.insights.tests.dashboard_helpers import risk
    ok = risk(lots[0], 5, 10, 20)

    def risks_and_steps(lot_ids, settings=None, lots=None, as_of=None):
        return LotRiskStepBatch(
            lots=[LotRiskStep(lot_id=ok.lot_id, risk=ok, critical_path=None)],
            failed=[proc_or.LotRiskFailure(lot_id="2", error="TypeError")],
            run_info=run_info(thin_steps=("board_date",)))

    monkeypatch.setattr(proc_or, "lot_risks_and_steps", risks_and_steps)
    ctx = load_context(f(), include_risk=True)
    assert ctx.risks == {"1": ok} and ctx.risk_failures == {"2": "TypeError"}
    assert ctx.run_info.thin_steps == ["board_date"]


def _step_entry(of, step=None, path_error=None, current_step=None):
    """A batch entry for a lot: a risk, and a path whose remaining bottleneck is `step` (no path when None)."""
    from modules.insights.tests.dashboard_helpers import risk
    built = risk(of, 5, 10, 20).model_copy(update={"current_step": current_step})
    path = None
    if step is not None:
        path = CriticalPathResult(
            lot_id=of.id, n=of.n, status=of.status, critical_path=[], steps=[], projected_signature=None,
            j120=None, slack_days=None, bottleneck_step=None, remaining_bottleneck_step=step)
    return LotRiskStep(lot_id=of.id, risk=built, critical_path=path, path_error=path_error)


def _fake_batch(monkeypatch, make, calls):
    def risks_and_steps(lot_ids, settings=None, lots=None, as_of=None):
        calls.append({"ids": list(lot_ids), "lots": lots, "as_of": as_of, "settings": settings})
        return make(list(lot_ids), len(calls))

    monkeypatch.setattr(proc_or, "lot_risks_and_steps", risks_and_steps)


def test_loader_collects_blocking_steps(monkeypatch):
    lots = [lot(1, "opened", opening=-10), lot(2, "opened", opening=-11)]
    fake_sources(monkeypatch, lots, {})
    entries = [_step_entry(lots[0], step="board_date"), _step_entry(lots[1], current_step="evaluation_report")]
    _fake_batch(monkeypatch, lambda ids, n: LotRiskStepBatch(lots=entries, failed=[], run_info=run_info()), [])
    ctx = load_context(f(), include_risk=True)
    assert ctx.blocking_steps == {"1": "board_date", "2": "evaluation_report"}


def test_path_failure_keeps_risk_without_step(monkeypatch):
    from modules.insights.dashboard_timeline import build_watchlist
    lots = [lot(1, "opened", opening=-10)]
    fake_sources(monkeypatch, lots, {})
    entry = _step_entry(lots[0], current_step="opening", path_error="ZeroDivisionError")
    _fake_batch(monkeypatch, lambda ids, n: LotRiskStepBatch(lots=[entry], failed=[], run_info=run_info()), [])
    ctx = load_context(f(), include_risk=True)
    assert "1" in ctx.risks and "1" not in ctx.risk_failures
    assert ctx.blocking_steps["1"] is None
    row = build_watchlist(ctx).rows[0]
    assert row.risk_status == "computed" and row.risk == entry.risk.risk and row.blocking_step is None


@pytest.mark.parametrize("count,sizes", [(4, [2, 2]), (5, [2, 2, 1])])
def test_batch_is_called_in_bounded_chunks(monkeypatch, count, sizes):
    monkeypatch.setattr(proc_or, "MAX_LOTS_PER_CALL", 2)
    lots = [lot(n, "opened", opening=-10) for n in range(1, count + 1)]
    fake_sources(monkeypatch, lots, {})
    calls: list = []
    infos = []

    def make(ids, n):
        infos.append(run_info(thin_steps=(f"call{n}",)))
        return LotRiskStepBatch(lots=[_step_entry(x, step="board_date") for x in lots if x.id in ids],
                                failed=[], run_info=infos[-1])

    _fake_batch(monkeypatch, make, calls)
    ctx = load_context(f(), include_risk=True)
    assert [len(c["ids"]) for c in calls] == sizes
    assert [i for c in calls for i in c["ids"]] == [x.id for x in lots]
    assert all(c["lots"] == lots and c["as_of"] == AS_OF and c["settings"] == ctx.settings for c in calls)
    assert ctx.run_info is infos[0]
    assert len(ctx.risks) == count


def test_every_chunk_is_kept_on_450_lots(monkeypatch):
    from modules.proc_contracts.contract import STEPS
    lots = [lot(n, "opened", opening=-10) for n in range(1, 451)]
    fake_sources(monkeypatch, lots, {})
    index = {x.id: i for i, x in enumerate(lots)}
    by_id = {x.id: x for x in lots}
    calls: list = []

    def make(ids, n):
        return LotRiskStepBatch(
            lots=[_step_entry(by_id[i], step=STEPS[index[i] % len(STEPS)]) for i in ids[1:]],
            failed=[proc_or.LotRiskFailure(lot_id=ids[0], error="TypeError")], run_info=run_info())

    _fake_batch(monkeypatch, make, calls)
    ctx = load_context(f(), include_risk=True)
    assert [len(c["ids"]) for c in calls] == [200, 200, 50]
    failed = {calls[0]["ids"][0], calls[1]["ids"][0], calls[2]["ids"][0]}
    expected = [x.id for x in lots if x.id not in failed]
    assert len(ctx.risks) == 447 and sorted(ctx.risks) == sorted(expected)
    assert ctx.blocking_steps == {i: STEPS[index[i] % len(STEPS)] for i in expected}
    assert ctx.risk_failures == {i: "TypeError" for i in failed}


def test_empty_eligible_set_still_returns_run_info(monkeypatch):
    fake_sources(monkeypatch, [lot(1, "opened")], {})
    calls: list = []
    _fake_batch(monkeypatch, lambda ids, n: LotRiskStepBatch(lots=[], failed=[], run_info=run_info()), calls)
    ctx = load_context(f(), include_risk=True)
    assert [c["ids"] for c in calls] == [[]]
    assert ctx.run_info is not None


def test_risks_equal_the_risk_only_batch(monkeypatch):
    real = proc_or.lot_risks_and_steps
    lots = [lot(1, "opened", opening=-20, sent_for_evaluation=-5), lot(2, "under_evaluation", opening=-40,
            sent_for_evaluation=-12), lot(3, "opened", opening=-10)]
    fake_sources(monkeypatch, lots, {})
    monkeypatch.setattr(proc_or, "lot_risks_and_steps", real)
    ctx = load_context(f(), include_risk=True)
    expected = {r.lot_id: r for r in proc_or.lot_risks_for(
        ["1", "2", "3"], ORSettings(), lots=lots, as_of=AS_OF).risks}
    assert expected and ctx.risks == expected


def test_loader_keeps_alerts_of_selected_lots_only(monkeypatch):
    calls: dict = {}
    lots = [lot(1, "opened", zone="North"), lot(2, "opened", zone="South")]
    fake_sources(monkeypatch, lots, calls)

    def alert(lot_id):
        return SimpleNamespace(lot_id=lot_id)

    monkeypatch.setattr(contracts, "list_alerts", lambda as_of=None: [alert("1"), alert("2")])
    ctx = load_context(f(zone="North"), include_risk=False)
    assert [a.lot_id for a in ctx.alerts] == ["1"]


def test_loader_rejects_invalid_filters_before_reading(monkeypatch):
    calls: dict = {}
    fake_sources(monkeypatch, [], calls)
    with pytest.raises(ValueError):
        load_context(f(start="bad"), include_risk=False)
    assert calls == {}


def test_context_helper_builds_without_io():
    ctx = context([lot(1, zone="North"), lot(2, zone="South")], filters=f(zone="North"), include_risk=False)
    assert ids(ctx.lots) == ["1"] and ctx.run_info is None and ctx.as_of == AS_OF


# ---- aggregate --------------------------------------------------------------------------------

def fake_builder_module(monkeypatch, name, fake):
    """Replace a builder module both in sys.modules and as the package attribute.

    Once the real module has been imported by another test, `from modules.insights import x`
    reads the package attribute, so patching sys.modules alone has no effect.
    """
    import modules.insights as package

    monkeypatch.setitem(sys.modules, f"modules.insights.{name}", fake)
    monkeypatch.setattr(package, name, fake, raising=False)


def test_aggregate_assembles_the_response(monkeypatch):
    seen = {}

    def builder(name):
        def build(ctx):
            seen[name] = ctx
            return f"<{name}>"
        return build

    timeline = SimpleNamespace(**{k: builder(k) for k in ("build_summary", "build_timeline", "build_watchlist")})
    plan = SimpleNamespace(**{k: builder(k) for k in ("build_signed", "build_durations", "build_plan_gaps")})
    fake_builder_module(monkeypatch, "dashboard_timeline", timeline)
    fake_builder_module(monkeypatch, "dashboard_plan", plan)


    ctx = context([lot(1, "opened", opening=-10, zone="North"), lot(2, zone="South")],
                  filters=f(zone="North"), risks={}, include_risk=True)
    monkeypatch.setattr(dashboard_context, "load_context", lambda filters, include_risk: ctx)
    # the builders are fakes returning strings: build the response unvalidated
    monkeypatch.setattr(dashboard, "RassedDashboard", lambda **kw: SimpleNamespace(**kw))
    out = dashboard.rassed_dashboard(f(zone="North"), include_risk=True)
    assert set(seen) == {"build_summary", "build_timeline", "build_watchlist", "build_signed",
                         "build_durations", "build_plan_gaps"}
    assert all(c is ctx for c in seen.values())
    assert out.risk_access == "full"
    assert (out.filters.lots_total, out.filters.lots_selected, out.filters.undated_excluded) == (2, 1, 0)
    assert out.filters.zone == "North"
    assert [o.value for o in out.options.zones] == ["North", "South"]
    assert out.simulation.label == "simulé" and out.simulation.seed == 42
    assert out.simulation.n_runs == 10_000 and out.simulation.lots_simulated == 0


def test_aggregate_restricted_has_no_simulation(monkeypatch):
    noop = SimpleNamespace(**{k: (lambda ctx: None) for k in (
        "build_summary", "build_timeline", "build_watchlist", "build_signed", "build_durations",
        "build_plan_gaps")})
    fake_builder_module(monkeypatch, "dashboard_timeline", noop)
    fake_builder_module(monkeypatch, "dashboard_plan", noop)
    ctx = context([lot(1)], include_risk=False)
    monkeypatch.setattr(dashboard_context, "load_context", lambda filters, include_risk: ctx)
    monkeypatch.setattr(dashboard, "RassedDashboard", lambda **kw: SimpleNamespace(**kw))
    out = dashboard.rassed_dashboard(f(), include_risk=False)
    assert out.risk_access == "restricted" and out.simulation is None
