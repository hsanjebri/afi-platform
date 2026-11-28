"""dalila_data service: picks the data source from DALILA_SOURCE and reports module health."""
from typing import TYPE_CHECKING

from sqlalchemy import text

from kernel.db import get_engine
from kernel.health import ModuleHealth
from modules.dalila_data.settings import get_dalila_settings

if TYPE_CHECKING:
    from modules.dalila_data.contract import DalilaSource

SCHEMA = "dalila_data"


def _source_name() -> str:
    return get_dalila_settings().source


def source() -> "DalilaSource":
    name = _source_name()
    if name == "imported":
        from modules.dalila_data.adapters.imported import ImportedSchemaSource
        return ImportedSchemaSource()
    raise RuntimeError(f"unknown DALILA_SOURCE value {name!r}; only 'imported' is built")


def health() -> ModuleHealth:
    try:
        with get_engine().connect() as conn:
            runs = conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.import_runs")).scalar_one()
            zones = conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.zones")).scalar_one()
            lots = conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.lots")).scalar_one()
        return ModuleHealth(module="dalila_data", status="ok", db_schema=SCHEMA,
                            details={"imported": runs > 0, "zones": zones, "lots": lots})
    except Exception as e:  # error type only: messages can carry connection strings
        return ModuleHealth(module="dalila_data", status="down", db_schema=SCHEMA,
                            details={"error": type(e).__name__})
