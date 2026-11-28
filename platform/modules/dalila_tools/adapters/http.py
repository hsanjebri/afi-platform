"""dalila_tools HTTP adapter (#198): the read routes of the map, zones and lots. Roles come from the session.

Roles are enforced by the API's permission table (app.access); routes here assume the guard has run. Errors carry a
reason code, never data: an unknown or hidden zone is a 404 with its closed word, a database without an import is a
503. Nothing is sent or notified.
"""
from fastapi import APIRouter, HTTPException

from modules.dalila_tools import contract
from modules.dalila_tools.contract import (
    DataChanged, DataNotImported, LotDetail, SubjectNotFound, ZoneLots, ZoneMap, ZoneMarkers,
)

router = APIRouter(prefix="/dalila", tags=["dalila_map"])


def _refused(exc: Exception) -> HTTPException:
    """Maps this module's errors to statuses; messages are fixed words, never a value from the data."""
    if isinstance(exc, SubjectNotFound):
        return HTTPException(404, {"reason": exc.reason})
    if isinstance(exc, DataNotImported):
        return HTTPException(503, {"reason": "data_not_imported"})
    return HTTPException(503, {"reason": "data_changed"})


_HANDLED = (SubjectNotFound, DataNotImported, DataChanged)  # nothing broader: no bare Exception


@router.get("/zones", response_model=ZoneMarkers)
def get_zones() -> ZoneMarkers:
    """Every visible zone as a map marker, with its recorded centre and its outline flag."""
    try:
        return contract.zone_markers()
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.get("/zones/{zone_code}", response_model=ZoneMap)
def get_zone(zone_code: int) -> ZoneMap:
    """One visible zone on the map: its outline row (if any) and its full sheet."""
    try:
        return contract.zone_map(zone_code=zone_code)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.get("/zones/{zone_code}/lots", response_model=ZoneLots)
def get_zone_lots(zone_code: int) -> ZoneLots:
    """The lots of one visible zone with their footprints; unmatched footprints are listed apart."""
    try:
        return contract.zone_lots(zone_code=zone_code)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.get("/lots/{lot_id}", response_model=LotDetail)
def get_lot(lot_id: int) -> LotDetail:
    """One lot on the map: its sheet and the recorded distances of its zone."""
    try:
        return contract.lot_detail(lot_id=lot_id)
    except _HANDLED as exc:
        raise _refused(exc) from None
