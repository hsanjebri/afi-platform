"""The Monday brief draft: offers that expire this week, offers that expired last week, the critical lots and the
alerts of the synthesis, the committee sessions of the week and the sample penalties and budget.

Every figure is copied from a contract: the critical lots and the alerts from the synthesis (`build_fields`), the
committee load, the penalties and the budget from the dashboard's phase 2 charts (`insights.rassed_phase_two`), the
J120 dates from the tenders. Nothing is recomputed here, no model is called and nothing is sent: the brief is a
« projet à valider » that a person reads. No bidder name, amount of a tender or estimate is copied.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from modules.proc_drafts import service, synthesis
from modules.proc_drafts.contract import Draft, DraftCalculation, DraftRejected

MAX_EXPIRING = 10                                 # lines listed per expiry section; the totals count every lot
NOT_OPEN = frozenset({"signed", "unsuccessful"})  # no offer left to expire
SAMPLE_LABEL = "simulé"
UNAVAILABLE = "Les données des marchés sont indisponibles : note du lundi non préparée."


def week_bounds(as_of: date) -> tuple[date, date]:
    """The Monday and the Sunday of the week holding `as_of`; both days belong to the week."""
    start = as_of - timedelta(days=as_of.weekday())
    return start, start + timedelta(days=6)


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def _j120_between(tenders, first: date, last: date) -> list[dict[str, Any]]:
    """Open lots whose J120 day falls in [first, last], both days included, soonest first."""
    found = [lot for lot in tenders
             if lot.status not in NOT_OPEN and lot.j120 is not None and first <= lot.j120.date() <= last]
    found.sort(key=lambda lot: (lot.j120, synthesis._lot_sort_key(lot.id)))
    return [{"lot_id": lot.id, "lot": synthesis._label(lot.n, lot.id), "j120": lot.j120.date().isoformat()}
            for lot in found]


def build_weekly_fields(as_of: date, week_of: date) -> dict[str, Any]:
    """Every field of the brief, from the contracts. The week holds `week_of` (the Tunis date of the run); every
    figure is dated `as_of` (a pinned AS_OF, else the same day). Raises DraftRejected when the tender data is
    unavailable."""
    from modules.insights import contract as insights
    from modules.proc_contracts import contract as contracts
    week_start, week_end = week_bounds(week_of)
    base = synthesis.build_fields(as_of)   # critical lots and alerts: the figures of the synthesis, not recomputed
    try:
        tenders = contracts.list_tenders()
        charts = insights.rassed_phase_two(insights.DashboardFilters(), include_risk=True, as_of=as_of)
    except Exception:
        raise DraftRejected(UNAVAILABLE) from None
    expiring = _j120_between(tenders, week_start, week_end)
    expired = _j120_between(tenders, week_start - timedelta(days=7), week_start - timedelta(days=1))
    sessions = ([] if charts.committee_load is None else
                [{"kind": point.kind, "date": point.date.isoformat(), "used": point.used,
                  "capacity": point.capacity, "full": point.full}
                 for point in charts.committee_load.optimised if week_start <= point.date <= week_end])
    return {
        "as_of": as_of.isoformat(),
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "iso_week": iso_week(week_start),
        "expiring_this_week": expiring[:MAX_EXPIRING],
        "expiring_total": len(expiring),
        "expired_last_week": expired[:MAX_EXPIRING],
        "expired_last_week_total": len(expired),
        "critical_total": base["critical_total"],
        "critical": base["critical"],
        "uncomputed_total": base["uncomputed_total"],
        "uncomputed": base["uncomputed"],
        "alerts_total": base["alerts_total"],
        "alerts_urgent": base["alerts_urgent"],
        "sessions_this_week": sessions,
        "committee_load_status": charts.committee_load_status,
        "penalty_contracts": charts.penalties.contracts,
        "penalty_late_contracts": charts.penalties.late_contracts,
        "penalty_capped_contracts": charts.penalties.capped_contracts,
        "penalty_not_computable": charts.penalties.not_computable,
        "committed_total": str(charts.budget.committed_total),
        "paid_total": str(charts.budget.paid_total),
        "budget_undated": charts.budget.undated,
        "sample_label": SAMPLE_LABEL,
        "simulated_label": SAMPLE_LABEL,
        "observations": "",
    }


def weekly_brief(created_by: str = "system", now: datetime | None = None, store=None) -> Draft:
    from kernel import clock
    from kernel.config import get_settings
    at = service._now(now)
    week_of = clock.tunis_date(at)             # the week follows the real Tunis clock
    as_of = get_settings().as_of or week_of    # a pinned AS_OF only dates the facts
    fields = build_weekly_fields(as_of, week_of)
    calculation = DraftCalculation(
        name="weekly_brief", version="1",
        inputs={"as_of": fields["as_of"], "week_start": fields["week_start"], "week_end": fields["week_end"]},
        output={"expiring_total": fields["expiring_total"], "expired_last_week_total": fields["expired_last_week_total"],
                "critical_total": fields["critical_total"], "uncomputed_total": fields["uncomputed_total"],
                "alerts_total": fields["alerts_total"]})
    target = f"weekly:{fields['week_start']}:{synthesis.fingerprint(fields)}"
    title = f"Note du lundi, semaine du {date.fromisoformat(fields['week_start']).strftime('%d/%m/%Y')} (projet à valider)"
    draft = service.create_draft("weekly_brief", target, title, fields, created_by=created_by,
                                 calculation=calculation, now=at, store=store)
    # same repair as the synthesis: a creation that committed without its audit entry is completed on the next run
    first = draft.model_copy(update={"version": 1, "status": "pending"})
    service._audit(first, "created", draft.created_by, "system" if draft.created_by == "system" else "user",
                   draft.created_at)
    return draft
