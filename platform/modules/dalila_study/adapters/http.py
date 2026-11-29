"""dalila_study HTTP adapter: the project study PDF of a lot or a zone, for anonymous visitors.

The route is public (see app.access): it reads no session and logs no query value.
"""
from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from modules.dalila_study import contract
from modules.dalila_study.contract import StudyLanguage, StudyNotFound, StudyRequest, StudyUnavailable

router = APIRouter(prefix="/dalila", tags=["dalila_study"])


def _reason(status: int, reason: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"reason": reason})


@router.get("/study", response_model=None)
def get_study(
    lang: StudyLanguage = Query(...), lot_id: int | None = Query(default=None),
    zone_code: int | None = Query(default=None), requested_area: int | None = Query(default=None),
) -> Response:
    """The study as a PDF attachment. Exactly one of `lot_id` and `zone_code` is required."""
    try:
        request = StudyRequest(lot_id=lot_id, zone_code=zone_code, lang=lang, requested_area=requested_area)
    except ValidationError:
        return _reason(422, "invalid_request")
    try:
        file = contract.study_pdf(request)
    except StudyNotFound:
        return _reason(404, "not_found")
    except StudyUnavailable as error:
        return _reason(503, error.reason)
    return Response(file.content, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{file.file_name}"'})
