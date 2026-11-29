"""insights HTTP adapter: the Rassed dashboard, its phase 2 charts, its forecast, ask the data and the Dalila dashboard.

Roles are enforced by the API's permission table (app.access); the route reads the signed-in user from
request.state.user only to decide whether risk figures may be served (RISK_READERS).
"""
from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request

from modules.dalila_tools.contract import DataChanged, DataNotImported
from modules.identity.contract import has_any_role
from modules.insights import contract
from modules.insights.contract import (
    RISK_READERS, AskAnswer, AskRequest, DalilaDashboard, DalilaPhaseTwoPayload, DashboardFilters,
    InsightsUnavailable, PhaseTwoCharts, RassedDashboard, ZoneForecasts,
)

router = APIRouter(tags=["insights"])

_MAX = 100


@router.get("/dashboard/rassed", response_model=RassedDashboard)
def get_rassed_dashboard(
    request: Request,
    start: str | None = Query(None, max_length=_MAX),
    end: str | None = Query(None, max_length=_MAX),
    zone: str | None = Query(None, max_length=_MAX),
    procedure: str | None = Query(None, max_length=_MAX),
    directorate: str | None = Query(None, max_length=_MAX),
) -> RassedDashboard:
    """Every chart series of the dashboard; band, percentiles and risk only for the roles that read risk."""
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    filters = DashboardFilters(start=start, end=end, zone=zone, procedure=procedure, directorate=directorate)
    try:
        return contract.rassed_dashboard(filters, include_risk=has_any_role(user, RISK_READERS))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/dashboard/dalila", response_model=DalilaDashboard)
def get_dalila_dashboard(
    start: date | None = Query(None), end: date | None = Query(None),
) -> DalilaDashboard:
    """The four Dalila views over released summary cells only. Default window: 30 days ending yesterday (Tunis)."""
    try:
        start, end = contract.resolve_dalila_window(start, end)
        return contract.dalila_dashboard(start, end)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except InsightsUnavailable:
        raise HTTPException(503, {"reason": "summaries_unavailable"}) from None
    except DataNotImported:      # no supply to compare with: the screen is refused, never shown with invented zeros
        raise HTTPException(503, {"reason": "data_not_imported"}) from None
    except DataChanged:
        raise HTTPException(503, {"reason": "data_changed"}) from None
@router.get("/dashboard/rassed/phase-two", response_model=PhaseTwoCharts)
def get_rassed_phase_two(
    request: Request,
    start: str | None = Query(None, max_length=_MAX),
    end: str | None = Query(None, max_length=_MAX),
    zone: str | None = Query(None, max_length=_MAX),
    procedure: str | None = Query(None, max_length=_MAX),
    directorate: str | None = Query(None, max_length=_MAX),
) -> PhaseTwoCharts:
    """The phase 2 charts on their own route: committee load runs a solver, so phase 1 never waits for it."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    filters = DashboardFilters(start=start, end=end, zone=zone, procedure=procedure, directorate=directorate)
    try:
        return contract.rassed_phase_two(filters, include_risk=has_any_role(user, RISK_READERS))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/dashboard/dalila/phase-two", response_model=DalilaPhaseTwoPayload)
def get_dalila_phase_two(
    day_from: date | None = Query(None), day_to: date | None = Query(None),
) -> DalilaPhaseTwoPayload:
    """Journey, language, channel and incentive views over released cells; same default window as phase 1."""
    try:
        day_from, day_to = contract.resolve_dalila_window(day_from, day_to)
        return contract.dalila_phase_two(day_from, day_to)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except InsightsUnavailable:
        raise HTTPException(503, {"reason": "summaries_unavailable"}) from None


@router.get("/dashboard/rassed/forecast", response_model=ZoneForecasts)
def get_rassed_forecast(
    request: Request,
    start: str | None = Query(None, max_length=_MAX),
    end: str | None = Query(None, max_length=_MAX),
    zone: str | None = Query(None, max_length=_MAX),
    procedure: str | None = Query(None, max_length=_MAX),
    directorate: str | None = Query(None, max_length=_MAX),
) -> ZoneForecasts:
    """Per-zone finish dates of the open lots, simulated; restricted readers get the status and no date."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    filters = DashboardFilters(start=start, end=end, zone=zone, procedure=procedure, directorate=directorate)
    try:
        return contract.rassed_forecast(filters, include_risk=has_any_role(user, RISK_READERS))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/dashboard/rassed/ask", response_model=AskAnswer)
def post_rassed_ask(request: Request, body: AskRequest) -> AskAnswer:
    """Ask the data: a French or Arabic question, answered from a fixed metric list. The text is never logged."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    try:
        return contract.ask_data(body.question, include_risk=has_any_role(user, RISK_READERS))
    except ValueError:
        raise HTTPException(422, "Question refusée.") from None
