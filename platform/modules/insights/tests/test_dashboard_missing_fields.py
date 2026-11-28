"""Every optional source field the dashboard builders read, blanked one at a time.

Each case builds a context with one field null and checks that the response models validate, the record is
kept, its reason or unknown mark is present and the matching counter moves. A coverage test fails when a
source model gains an optional field that is not classified in CASES.
"""
import sys
import types
import typing
from types import SimpleNamespace

from modules.insights.contract import (
    UNSET, DashboardFilters, OfferTimeline, PlanGaps, SignedSeries, StepDurations, Summary, Watchlist,
)
from modules.insights.dashboard_context import filter_options
from modules.insights.dashboard_plan import LINKED_STEPS, build_durations, build_plan_gaps, build_signed
from modules.insights.dashboard_timeline import build_summary, build_timeline, build_watchlist
from modules.insights.tests.dashboard_helpers import AS_OF, context, lot, match, plan_item, risk
from modules.proc_contracts.contract import PlanItem, PlanMatch, StepGap, TenderLot
from modules.proc_or.contract import LotRisk

NOT_READ = "not read"
PLAN_STEPS_READ = ("notify", "publish", *LINKED_STEPS)
TRACKED = {"open_offers": "opening", "purchasing_commission": "evaluation_report",
           "send_to_markets_commission": "commission_submission"}

# (model, optional field) -> the test case in this module that covers it, or "not read".
CASES: dict[tuple[str, str], str] = {
    ("TenderLot", "lot_index"): "test_blank_tenderlot_lot_index",
    ("TenderLot", "reference"): "test_blank_tenderlot_reference",
    ("TenderLot", "nature"): "test_blank_tenderlot_nature",
    ("TenderLot", "zone"): "test_blank_tenderlot_zone",
    ("TenderLot", "directorate"): "test_blank_tenderlot_directorate",
    ("TenderLot", "plan_month"): "test_blank_tenderlot_plan_month",
    ("TenderLot", "tuneps_insertion"): "test_blank_tenderlot_tuneps_insertion",
    ("TenderLot", "opening"): "test_blank_tenderlot_opening",
    ("TenderLot", "sent_for_evaluation"): "test_blank_tenderlot_sent_for_evaluation",
    ("TenderLot", "evaluation_report"): "test_blank_tenderlot_evaluation_report",
    ("TenderLot", "commission_submission"): "test_blank_tenderlot_commission_submission",
    ("TenderLot", "board_date"): "test_blank_tenderlot_board_date",
    ("TenderLot", "signature_date"): "test_blank_tenderlot_signature_date",
    ("TenderLot", "j60"): "test_blank_tenderlot_j60",
    ("TenderLot", "j90"): "test_blank_tenderlot_j90",
    ("TenderLot", "j120"): "test_blank_tenderlot_j120",
    ("TenderLot", "j120_minus_45"): "test_blank_tenderlot_j120_minus_45",
    ("PlanItem", "planned.notify"): "test_blank_planitem_planned_notify",
    ("PlanItem", "planned.publish"): "test_blank_planitem_planned_publish",
    ("PlanItem", "planned.open_offers"): "test_blank_planitem_planned_open_offers",
    ("PlanItem", "planned.purchasing_commission"): "test_blank_planitem_planned_purchasing_commission",
    ("PlanItem", "planned.send_to_markets_commission"): "test_blank_planitem_planned_send_to_markets_commission",
    ("PlanMatch", "plan_n"): "test_blank_planmatch_plan_n",
    ("StepGap", "tracked_step"): "test_blank_stepgap_tracked_step",
    ("LotRisk", "risk"): "test_blank_lotrisk_risk",
    ("LotRisk", "signature_p10"): "test_blank_lotrisk_signature_p10",
    ("LotRisk", "signature_p50"): "test_blank_lotrisk_signature_p50",
    ("LotRisk", "signature_p90"): "test_blank_lotrisk_signature_p90",
    # Optional fields no builder reads (J120 and days left come from TenderLot, not from LotRisk).
    **{("TenderLot", f): NOT_READ for f in (
        "lot", "row", "object", "kind", "contract_days", "commission_file_complete", "registration_date",
        "commission_number", "commission_opinion", "board_number", "board_opinion", "awardee", "amount_tnd",
        "evaluation_days", "dg_authorization_needed", "days_left_to_j120", "governorate")},
    **{("PlanItem", f): NOT_READ for f in ("estimated_cost_kdt", "duration_days", "method", "procedure", "funding")},
    **{("PlanMatch", f): NOT_READ for f in ("score", "reason", "zone")},
    **{("StepGap", f): NOT_READ for f in ("planned", "actual", "months_late")},
    **{("LotRisk", f): NOT_READ for f in ("lot", "j120", "days_left", "current_step", "elapsed_days")},
}


def full(n: int = 1, blank: tuple[str, ...] = (), **over) -> TenderLot:
    """A lot with every step dated (offsets from AS_OF), published, J120 21 days ahead."""
    steps = dict(opening=-100, sent_for_evaluation=-95, evaluation_report=-85, commission_submission=-75,
                 board_date=-65, signature_date=-55, plan_month=-130, tuneps_insertion=-110)
    steps.update(over)
    return lot(n, zone="Zone-A", nature="Nature-A", directorate="Dir-A", blank=blank, **steps)


def gaps() -> tuple[StepGap, ...]:
    return tuple(StepGap(step=s, tracked_step=t, planned=None, actual=None, months_late=None)
                 for s, t in TRACKED.items())


def plan_line(**over) -> PlanItem:
    months = dict(notify="2026-06", publish="2026-03", open_offers="2026-04", purchasing_commission="2026-05",
                  send_to_markets_commission="2026-06")
    months.update(over)
    return plan_item(1, **months)


def built(ctx) -> SimpleNamespace:
    """Every builder, each response re-validated from its own dump."""
    return SimpleNamespace(
        summary=Summary.model_validate(build_summary(ctx).model_dump()),
        timeline=OfferTimeline.model_validate(build_timeline(ctx).model_dump()),
        watchlist=Watchlist.model_validate(build_watchlist(ctx).model_dump()),
        signed=SignedSeries.model_validate(build_signed(ctx).model_dump()),
        durations=StepDurations.model_validate(build_durations(ctx).model_dump()),
        plan_gaps=PlanGaps.model_validate(build_plan_gaps(ctx).model_dump()))


def step_of(out, key: str):
    return next(s for s in out.plan_gaps.steps if s.step == key)


def durations_of(out) -> dict[str, int]:
    return {s.step: s.cases for s in out.durations.steps}


# ---- TenderLot: labels ------------------------------------------------------------------------

def test_blank_tenderlot_lot_index():
    out = built(context([full(1, lot_index=None).model_copy(update={"id": "1.2", "lot_index": None})]))
    assert out.timeline.rows[0].lot_id == "1.2" and out.timeline.rows[0].lot_index is None
    assert out.watchlist.rows[0].lot_index is None and out.summary.lots == 1


def test_blank_tenderlot_reference():
    out = built(context([full(1, blank=("reference",))]))
    assert out.timeline.rows[0].reference is None and out.watchlist.rows[0].reference is None
    assert out.summary.lots == 1


# ---- TenderLot: filter fields -----------------------------------------------------------------

def _unset_case(field: str, filter_name: str, options_name: str):
    lots = [full(1, blank=(field,)), full(2)]
    ctx = context(lots, filters=DashboardFilters(**{filter_name: UNSET}))
    out = built(ctx)
    assert [lt.n for lt in ctx.lots] == [1] and out.summary.lots == 1
    options = getattr(filter_options(lots), options_name)
    assert [(o.value, o.count) for o in options] == [("Zone-A" if field == "zone" else
                                                       "Nature-A" if field == "nature" else "Dir-A", 1),
                                                      (UNSET, 1)]
    assert [lt.n for lt in context(lots, filters=DashboardFilters(**{filter_name: "Dir-A" if field == "directorate"
                                   else "Nature-A" if field == "nature" else "Zone-A"})).lots] == [2]


def test_blank_tenderlot_nature():
    _unset_case("nature", "procedure", "procedures")


def test_blank_tenderlot_zone():
    _unset_case("zone", "zone", "zones")


def test_blank_tenderlot_directorate():
    _unset_case("directorate", "directorate", "directorates")


# ---- TenderLot: launch month ------------------------------------------------------------------

PERIOD = DashboardFilters(start="2026-01", end="2026-12")


def test_blank_tenderlot_plan_month():
    out = built(context([full(1, blank=("plan_month",))]))
    row = step_of(out, "launch").rows[0]
    assert (row.reason, row.planned_month) == ("no_planned_month", None) and row.actual_month is not None
    assert step_of(out, "launch").missing_planned == 1
    kept = context([full(1, blank=("plan_month", "tuneps_insertion"))], filters=PERIOD)
    assert len(kept.lots) == 1 and kept.undated_excluded == 0     # the opening still dates it


def test_blank_tenderlot_tuneps_insertion():
    out = built(context([full(1, blank=("tuneps_insertion",))]))
    row = step_of(out, "launch").rows[0]
    assert (row.reason, row.actual_month) == ("not_started", None) and row.planned_month is not None
    assert step_of(out, "launch").missing_actual == 1
    kept = context([full(1, blank=("tuneps_insertion",))], filters=PERIOD)
    assert len(kept.lots) == 1 and kept.undated_excluded == 0


def test_blank_tenderlot_opening():
    ctx = context([full(1, blank=("opening",))])
    out = built(ctx)
    assert out.timeline.rows == [] and [u.lot_id for u in out.timeline.undated] == ["1"]
    assert out.timeline.undated[0].reason == "missing_dates"
    assert out.timeline.heading.key == "timeline.onlyUndated" and out.watchlist.heading.key == "watchlist.onlyUndated"
    assert out.summary.missing_dates == 1 and out.summary.risk_not_computed == 1 and out.summary.lots == 1
    # with none of plan month, TUNEPS insertion and opening, a period leaves the lot out and counts it
    gone = context([full(1, blank=("opening", "tuneps_insertion", "plan_month"))], filters=PERIOD)
    assert gone.lots == [] and gone.undated_excluded == 1
    assert built(gone).summary.lots == 0


# ---- TenderLot: steps -------------------------------------------------------------------------

def test_blank_tenderlot_sent_for_evaluation():
    out = built(context([full(1, blank=("sent_for_evaluation",))]))
    cases = durations_of(out)
    assert cases["sent_for_evaluation"] == 0 and cases["evaluation_report"] == 0
    assert cases["opening"] == 1 and cases["commission_submission"] == 1 and out.summary.lots == 1


def test_blank_tenderlot_evaluation_report():
    plan, links = (plan_line(),), [match(1, 1, steps=gaps())]
    out = built(context([full(1, blank=("evaluation_report",))], plan=plan, matches=links))
    cases = durations_of(out)
    assert cases["evaluation_report"] == 0 and cases["commission_submission"] == 0 and cases["sent_for_evaluation"] == 1
    gap = step_of(out, "purchasing_commission")
    assert [(r.reason, r.actual_month) for r in gap.rows] == [("not_started", None)] and gap.missing_actual == 1
    # another selected lot of the same tender supplies the actual month
    both = built(context([full(1, blank=("evaluation_report",)), full(1).model_copy(update={"id": "1.2"})],
                         plan=plan, matches=links))
    assert step_of(both, "purchasing_commission").rows[0].reason is None


def test_blank_tenderlot_commission_submission():
    plan, links = (plan_line(),), [match(1, 1, steps=gaps())]
    out = built(context([full(1, blank=("commission_submission",))], plan=plan, matches=links))
    cases = durations_of(out)
    assert cases["commission_submission"] == 0 and cases["board_date"] == 0 and cases["evaluation_report"] == 1
    gap = step_of(out, "send_to_markets_commission")
    assert [(r.reason, r.actual_month) for r in gap.rows] == [("not_started", None)] and gap.missing_actual == 1


def test_blank_tenderlot_board_date():
    out = built(context([full(1, blank=("board_date",))], plan=(plan_line(),)))
    assert all(p.approved == 0 and p.approved_cum == 0 for p in out.signed.months)
    assert out.signed.approved_without_signature == 0
    assert sum(p.signed for p in out.signed.months) == 1
    assert durations_of(out)["board_date"] == 0 and durations_of(out)["signature_date"] == 0


def test_blank_tenderlot_signature_date():
    out = built(context([full(1, blank=("signature_date",))], plan=(plan_line(),)))
    assert sum(p.approved for p in out.signed.months) == 1 and sum(p.signed for p in out.signed.months) == 0
    assert out.signed.approved_without_signature == 1
    assert out.signed.heading.key == "signed.noSignatureDates"


# ---- TenderLot: J checkpoints -----------------------------------------------------------------

def _marks(out) -> dict:
    return {m.key: m for m in out.watchlist.rows[0].milestones}


def test_blank_tenderlot_j60():
    out = built(context([lot(1, opening=-10, blank=("j60",))]))
    row = out.watchlist.rows[0]
    assert (_marks(out)["j60"].date, _marks(out)["j60"].fraction) == (None, None)
    assert _marks(out)["j90"].date is not None and row.band == "unknown"
    assert out.watchlist.total == 1 and out.timeline.rows[0].risk_status == "simulation_failed"


def test_blank_tenderlot_j90():
    out = built(context([lot(1, opening=-70, blank=("j90",))]))     # J60 reached, J90 unknown
    assert (_marks(out)["j90"].date, _marks(out)["j90"].fraction) == (None, None)
    assert out.watchlist.rows[0].band == "unknown" and out.watchlist.total == 1
    early = built(context([lot(1, opening=-10, blank=("j90",))]))    # before J60: still safe
    assert early.watchlist.rows[0].band == "safe"


def test_blank_tenderlot_j120_minus_45():
    out = built(context([lot(1, opening=-10, blank=("j120_minus_45",))]))
    mark = _marks(out)["j120_minus_45"]
    assert (mark.date, mark.fraction) == (None, None)
    assert out.watchlist.rows[0].band == "safe"
    assert out.watchlist.rows[0].next_milestone.key == "j60"
    late = built(context([lot(1, opening=-70, blank=("j120_minus_45",))]))
    assert late.watchlist.rows[0].next_milestone.key == "j90"       # the unknown mark is skipped


def test_blank_tenderlot_j120():
    out = built(context([lot(1, opening=-10, blank=("j120",))]))
    assert out.timeline.rows == [] and [u.lot_id for u in out.timeline.undated] == ["1"]
    assert out.watchlist.undated[0].reason == "missing_dates" and out.watchlist.heading.key == "watchlist.onlyUndated"
    assert out.summary.missing_dates == 1 and out.summary.j120_expired == 0 and out.summary.risk_not_computed == 1


# ---- PlanItem.planned -------------------------------------------------------------------------

def test_blank_planitem_planned_notify():
    for blanked in (plan_line(notify=None), plan_item(1, publish="2026-03")):    # null and absent
        out = built(context([full(1)], plan=(blanked,)))
        assert out.signed.plan_lines_without_month == 1
        assert sum(p.planned for p in out.signed.months) == 0


def test_blank_planitem_planned_publish():
    for blanked in (plan_line(publish=None), plan_item(1, notify="2026-06")):
        out = built(context([full(1)], plan=(blanked,), filters=PERIOD))
        assert out.signed.plan_lines_without_publish_month == 1
        assert out.signed.plan_lines_without_month == 0 and sum(p.planned for p in out.signed.months) == 0
        # without a period the publish month is not needed
        assert built(context([full(1)], plan=(blanked,))).signed.plan_lines_without_publish_month == 0


def _blank_linked_step(step: str):
    for blanked in (plan_line(**{step: None}), plan_item(1, **{k: v for k, v in plan_line().planned.items()
                                                              if k != step})):
        out = built(context([full(1)], plan=(blanked,), matches=[match(1, 1, steps=gaps())]))
        gap = step_of(out, step)
        assert [(r.reason, r.planned_month, r.months_late) for r in gap.rows] == [("no_planned_month", None, None)]
        assert gap.rows[0].actual_month is not None and gap.missing_planned == 1
        assert gap.heading.key == "planGap.noneLate"


def test_blank_planitem_planned_open_offers():
    _blank_linked_step("open_offers")


def test_blank_planitem_planned_purchasing_commission():
    _blank_linked_step("purchasing_commission")


def test_blank_planitem_planned_send_to_markets_commission():
    _blank_linked_step("send_to_markets_commission")


# ---- PlanMatch / StepGap ----------------------------------------------------------------------

def test_blank_planmatch_plan_n():
    plan = (plan_line(),)
    out = built(context([full(1)], plan=plan, matches=[match(1, None, "confirmed", steps=gaps())],
                        filters=DashboardFilters(zone="Zone-A")))
    assert out.signed.plan_lines_unlinked_excluded == 1 and sum(p.planned for p in out.signed.months) == 0
    for key in LINKED_STEPS:
        assert step_of(out, key).rows == [] and step_of(out, key).heading.key == "planGap.empty"
    assert len(step_of(out, "launch").rows) == 1                    # launch still comes from the tracking table
    linked = built(context([full(1)], plan=plan, matches=[match(1, 1, "confirmed", steps=gaps())],
                           filters=DashboardFilters(zone="Zone-A")))
    assert linked.signed.plan_lines_unlinked_excluded == 0          # the same entry with plan_n is linked


def test_blank_stepgap_tracked_step():
    for entry_steps in (tuple(g.model_copy(update={"tracked_step": None}) for g in gaps()), ()):
        out = built(context([full(1)], plan=(plan_line(),), matches=[match(1, 1, steps=entry_steps)]))
        for key in LINKED_STEPS:
            gap = step_of(out, key)
            assert [(r.reason, r.actual_month) for r in gap.rows] == [("not_started", None)]
            assert gap.missing_actual == 1 and gap.rows[0].planned_month is not None


# ---- LotRisk ----------------------------------------------------------------------------------

def _risk_ctx(**blank_or_value):
    one = lot(1, opening=-10)
    return context([one], risks={"1": risk(one, 5, 30, 60, **blank_or_value)})


def test_blank_lotrisk_risk():
    out = built(_risk_ctx(value=None))
    row, watch = out.timeline.rows[0], out.watchlist.rows[0]
    assert row.risk_status == "computed" and row.band is not None
    assert row.risk is None and row.risk_display is None
    assert watch.risk is None and watch.risk_display is None and watch.risk_status == "computed"


def _blank_percentile(field: str):
    out = built(_risk_ctx(blank=(field,)))
    row = out.timeline.rows[0]
    assert row.risk_status == "simulation_failed" and row.band is None
    assert row.risk is None and row.risk_display is None
    assert out.watchlist.rows[0].risk_status == "simulation_failed" and out.watchlist.total == 1
    assert out.summary.risk_not_computed == 1
    assert out.timeline.heading.key == "timeline.noneExpired"
    assert out.timeline.domain_end is not None


def test_blank_lotrisk_signature_p10():
    _blank_percentile("signature_p10")


def test_blank_lotrisk_signature_p50():
    _blank_percentile("signature_p50")


def test_blank_lotrisk_signature_p90():
    _blank_percentile("signature_p90")


# ---- coverage ---------------------------------------------------------------------------------

def test_fields_not_read_do_not_change_the_response():
    one = lot(1, opening=-10)
    base = built(context([one], risks={"1": risk(one, 5, 30, 60)}))
    changed_risk = risk(one, 5, 30, 60).model_copy(update={"j120": None, "days_left": 3, "current_step": "x"})
    other = built(context([one], risks={"1": changed_risk}))
    assert base.timeline.model_dump() == other.timeline.model_dump()
    assert base.watchlist.model_dump() == other.watchlist.model_dump()


def _admits_none(annotation) -> bool:
    return type(None) in typing.get_args(annotation) or annotation is type(None) or annotation is typing.Any


def test_every_optional_source_field_is_handled():
    found: set[tuple[str, str]] = set()
    for model in (TenderLot, PlanItem, PlanMatch, StepGap, LotRisk):
        for name, info in model.model_fields.items():
            if _admits_none(info.annotation):
                found.add((model.__name__, name))
    found |= {("PlanItem", f"planned.{step}") for step in PLAN_STEPS_READ}
    unclassified = sorted(found - CASES.keys())
    assert not unclassified, f"optional source fields with no case in CASES: {unclassified}"
    stale = sorted(CASES.keys() - found)
    assert not stale, f"CASES names fields that are not optional source fields: {stale}"
    module: types.ModuleType = sys.modules[__name__]
    missing = sorted(name for name in CASES.values()
                     if name != NOT_READ and not callable(getattr(module, name, None)))
    assert not missing, f"CASES names tests that do not exist: {missing}"
    assert all(name.startswith("test_blank_") for name in CASES.values() if name != NOT_READ)
    assert AS_OF  # the cases are built relative to the helpers' fixed day
