"""admin_console HTTP adapter: three routes that translate HTTP to `contract.py` calls.

Roles are enforced by the API's permission table (`app.access`, super_admin only); the route decides nothing.
"""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from kernel.telemetry import LogLevel
from modules.admin_console import contract
from modules.admin_console.contract import ModuleAdminDetail, ModuleAdminList, ModuleAdminRow

router = APIRouter(tags=["admin"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


class LogLevelBody(BaseModel):
    level: LogLevel


def _not_found() -> HTTPException:
    return HTTPException(404, "unknown module")


@router.get("/admin/modules", response_model=ModuleAdminList)
def get_modules() -> ModuleAdminList:
    """Every module with its calls, errors, p95 and log level; failing modules come first."""
    return contract.list_modules()


@router.get("/admin/modules/{module}", response_model=ModuleAdminDetail)
def get_module(module: str, limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)) -> ModuleAdminDetail:
    """One module's row and its last calls, newest first."""
    try:
        return contract.module_detail(module, limit)
    except contract.UnknownModule:
        raise _not_found() from None


@router.put("/admin/modules/{module}/log-level", response_model=ModuleAdminRow)
def put_log_level(module: str, body: LogLevelBody) -> ModuleAdminRow:
    """Change the effective log level of one module; an explicit super_admin action."""
    try:
        return contract.set_log_level(module, body.level)
    except contract.UnknownModule:
        raise _not_found() from None
