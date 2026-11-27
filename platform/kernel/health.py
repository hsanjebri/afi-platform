"""Module health envelope: every module's contract.py exposes `health() -> ModuleHealth`."""
from typing import Any, Literal

from pydantic import BaseModel, Field

HealthStatus = Literal["ok", "degraded", "down", "stub"]


class ModuleHealth(BaseModel):
    module: str
    status: HealthStatus
    db_schema: str | None = None   # PostgreSQL schema owned by the module
    details: dict[str, Any] = Field(default_factory=dict)


def stub_health(module: str, db_schema: str | None, planned: list[str]) -> ModuleHealth:
    return ModuleHealth(module=module, status="stub", db_schema=db_schema, details={"planned": planned})
