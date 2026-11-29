from fastapi import APIRouter, Depends, HTTPException, Response

from modules.identity import contract as identity
from modules.identity.contract import User
from modules.proc_importers.contract import TrackingExportError, export_tracking

router = APIRouter(tags=["exports"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/exports/tracking")
def get_tracking_export(user: User = Depends(identity.current_user)) -> Response:
    """AFI's tracking table, built by code. Downloading it sends nothing to anyone."""
    try:
        export = export_tracking(user.id)
    except TrackingExportError as exc:
        raise HTTPException(409, str(exc)) from None
    return Response(content=export.content, media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="{export.file_name}"',
        "Cache-Control": "no-store"})
