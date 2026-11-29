"""insights HTTP adapter: the Rassed dashboard, one typed route.

Roles are enforced by the API's permission table (app.access); the route reads the signed-in user from
request.state.user only to decide whether risk figures may be served (RISK_READERS).
"""
from fastapi import APIRouter, HTTPException, Query, Request

from modules.identity.contract import has_any_role
from modules.insights import contract
from modules.insights.contract import RISK_READERS, DashboardFilters, RassedDashboard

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
