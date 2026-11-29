"""The Dalila Monday brief draft (#40): what visitors did last week, from released cells only.

Every figure is copied from `insights.dalila_dashboard` and `insights.dalila_phase_two` over the previous Monday..Sunday.
Nothing is recomputed here, no model is called, no visitor word, device or conversation id is copied (the insights
cells are codes and counts), and nothing is sent: the brief is a « projet à valider » that a person reads. A cell
held back below the session threshold is absent from the lists, never a 0; when nothing at all is released the brief
says so (`no_data`) instead of showing zeros.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from modules.proc_drafts import service, synthesis
from modules.proc_drafts.contract import Draft, DraftCalculation, DraftRejected

UNAVAILABLE = "Les données Dalila sont indisponibles : note du lundi non préparée."
NO_DATA = "Aucune donnée publiable"


def week_start(as_of: date) -> date:
    """The Monday of the week holding `as_of` (a Monday is its own week start)."""
    return as_of - timedelta(days=as_of.weekday())


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def build_fields(as_of: date) -> dict[str, Any]:
    """Every field of the brief. The reported window is the Monday..Sunday before the week of `as_of`."""
    from modules.insights import contract as insights
    monday = week_start(as_of)
    window_from, window_to = monday - timedelta(days=7), monday - timedelta(days=1)
    try:
        dash = insights.dalila_dashboard(window_from, window_to)
        phase_two = insights.dalila_phase_two(window_from, window_to)
    except Exception:
        raise DraftRejected(UNAVAILABLE) from None
    journey = [{"step": c.step, "day": c.day.isoformat(), "n_sessions": c.n_sessions, "continuation": c.continuation}
               for c in phase_two.journey]
    language = [{"language": c.language, "day": c.day.isoformat(), "n_sessions": c.n_sessions}
                for c in phase_two.language]
    channel = [{"channel": c.channel, "day": c.day.isoformat(), "n_sessions": c.n_sessions}
               for c in phase_two.channel.cells]
    unmet = [{"day": c.day.isoformat(), "n_events": c.n_events, "n_sessions": c.n_sessions}
             for c in dash.unmet_demand.daily_total]
    unanswered = [{"day": d.day.isoformat(), "unanswered": d.unanswered, "turns": d.turns, "rate": d.rate}
                  for d in dash.unanswered.days]
    zones = [{"zone_code": r.zone_code, "zone_name_fr": r.zone_name_fr, "supply_lots": r.supply_lots,
              "demand_searches": r.demand_searches}
             for r in dash.demand_supply.rows if r.demand_searches is not None]
    return {
        "as_of": as_of.isoformat(),
        "week_start": monday.isoformat(),
        "window_from": window_from.isoformat(),
        "window_to": window_to.isoformat(),
        "iso_week": iso_week(monday),
        "min_sessions": phase_two.min_sessions,
        "no_data": not (journey or language or channel or unmet or unanswered or zones),
        "journey": journey,
        "language": language,
        "channel_status": phase_two.channel.status,
        "channel": channel,
        "incentives_status": phase_two.incentives.status,
        "unmet_daily": unmet,
        "unanswered_days": unanswered,
        "demand_zones": zones,
        "observations": "",
    }


def dalila_weekly_brief(created_by: str = "system", now: datetime | None = None, store=None) -> Draft:
    from kernel.config import get_settings
    at = service._now(now)
    as_of = get_settings().today()
    fields = build_fields(as_of)
    calculation = DraftCalculation(
        name="dalila_weekly_brief", version="1",
        inputs={"as_of": fields["as_of"], "window_from": fields["window_from"], "window_to": fields["window_to"]},
        output={"no_data": fields["no_data"], "journey_cells": len(fields["journey"]),
                "language_cells": len(fields["language"]), "channel_cells": len(fields["channel"])})
    target = f"dalila_weekly:{fields['week_start']}:{synthesis.fingerprint(fields)}"
    title = (f"Note Dalila du lundi, semaine du {date.fromisoformat(fields['week_start']).strftime('%d/%m/%Y')} "
             "(projet à valider)")
    draft = service.create_draft("dalila_weekly_brief", target, title, fields, created_by=created_by,
                                 calculation=calculation, now=at, store=store)
    # a creation that committed without its audit entry is completed on the next run (same repair as weekly.py)
    first = draft.model_copy(update={"version": 1, "status": "pending"})
    service._audit(first, "created", draft.created_by, "system" if draft.created_by == "system" else "user",
                   draft.created_at)
    return draft
