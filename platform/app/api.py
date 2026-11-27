"""FastAPI entry point: `uvicorn app.api:app --app-dir platform`. Routers come from modules."""
import importlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.bus import connected
from kernel.health import ModuleHealth
from modules.audit.adapters.http import router as audit_router
from modules.proc_contracts.adapters.http import router as contracts_router
from modules.proc_or.adapters.http import router as or_router
from modules.proc_rules.adapters.http import router as rules_router

# every module of the monolith; each exposes contract.health()
MODULES = [
    # shared platform
    "inference", "language", "voice", "retrieval", "guards", "identity", "audit", "insights",
    # Rassed (procurement)
    "proc_importers", "proc_rules", "proc_legal", "proc_contracts", "proc_or",
]

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    with connected("api", consume=True):
        yield


app = FastAPI(title="AFI platform API", version="0.1.0", lifespan=lifespan,
              description="Dalila and Rassed. Computations only: humans decide (BF18).")
app.include_router(contracts_router)
app.include_router(or_router)
app.include_router(rules_router)
app.include_router(audit_router)


def module_health(name: str) -> ModuleHealth:
    return importlib.import_module(f"modules.{name}.contract").health()


def _health_route(name: str):
    def route() -> ModuleHealth:
        return module_health(name)
    route.__name__ = f"health_{name}"
    return route


for _name in MODULES:
    app.get(f"/health/{_name}", response_model=ModuleHealth, tags=["health"],
            summary=f"Health of module {_name}")(_health_route(_name))


@app.get("/health", tags=["health"])
def health() -> dict:
    """Overall status: degraded as soon as one module is down or degraded (stubs are fine)."""
    statuses = {name: module_health(name).status for name in MODULES}
    bad = any(s in ("down", "degraded") for s in statuses.values())
    return {"status": "degraded" if bad else "ok", "modules": statuses}


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")
