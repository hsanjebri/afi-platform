"""FastAPI entry point: `uvicorn app.api:app --app-dir platform`. Routers come from modules."""
import importlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse

from app import readiness
from app.access import enforce_access
from app.bus import connected
from kernel.health import ModuleHealth
from kernel.telemetry import configure_telemetry
from kernel.telemetry.asgi import TelemetryMiddleware, fastapi_kwargs
from modules.audit.adapters.http import router as audit_router
from modules.dalila_activities.adapters.http import router as activities_router
from modules.dalila_assistant import contract as dalila_assistant
from modules.dalila_assistant.adapters.http import router as dalila_assistant_router
from modules.dalila_conversation.adapters.http import router as dalila_conversation_router
from modules.dalila_sources.adapters.http import router as dalila_sources_router
from modules.dalila_tools.adapters.http import router as dalila_map_router
from modules.dalila_widget import contract as dalila_widget
from modules.dalila_widget.adapters.http import router as widget_router
from modules.identity import contract as identity
from modules.identity.adapters.http import redacted_validation_error
from modules.identity.adapters.http import router as identity_router
from modules.admin_console.adapters.http import router as admin_console_router
from modules.inference.adapters.http import router as inference_router
from modules.insights.adapters.http import router as insights_router
from modules.proc_assistant.adapters.http import router as assistant_router
from modules.proc_conversation.adapters.http import router as conversation_router
from modules.proc_legal_assistant.adapters.http import router as legal_assistant_router
from modules.proc_contracts.adapters.http import router as contracts_router
from modules.proc_drafts.adapters.http import router as drafts_router
from modules.proc_evaluation.adapters.http import router as evaluation_router
from modules.proc_execution.adapters.http import router as execution_router
from modules.proc_importers.adapters.http import router as importers_router
from modules.proc_legal.adapters.http import router as legal_router
from modules.proc_or.adapters.http import router as or_router
from modules.proc_preparation.adapters.http import router as preparation_router
from modules.proc_rules.adapters.http import router as rules_router
from modules.proc_watch.adapters.http import router as watch_router
from modules.dalila_study.adapters.http import router as study_router
from modules.voice.adapters.http import router as voice_router

# every module of the monolith; each exposes contract.health()
MODULES = [
    # shared platform
    "inference", "language", "voice", "retrieval", "guards", "identity", "audit", "insights", "ocr",
    # Rassed (procurement)
    "proc_importers", "proc_rules", "proc_legal", "proc_contracts", "proc_or", "proc_drafts",
    "proc_execution", "proc_assistant", "proc_watch",
    # Dalila (land data)
    "dalila_data",
    # Dalila (sources reader)
    "dalila_sources",
    # Dalila (activity rules)
    "dalila_activities",
    # Dalila (ontology)
    "dalila_ontology",
    # Dalila (semantic)
    "dalila_semantic",
    # Dalila (guided conversation)
    "dalila_conversation",
    # Dalila (widget)
    "dalila_widget",
    # admin console (runtime view of the other modules)
    "admin_console",
]

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_telemetry("api")  # after the server built its own logging config
    log.info("Super administrateur: %s", identity.ensure_super_admin())  # SeedRefused stops the start
    dalila_widget.use_conversation_port(dalila_assistant.widget_port())  # the widget answers through the assistant
    with connected("api", consume=True):
        yield


app = FastAPI(title="AFI platform API", version="0.1.0", lifespan=lifespan,
              description="Dalila and Rassed. Computations only: humans decide (BF18).",
              dependencies=[Depends(enforce_access)], **fastapi_kwargs())
app.add_middleware(TelemetryMiddleware, service="api")
app.add_exception_handler(RequestValidationError, redacted_validation_error)
# the guard is attached again on each router: it runs once per request whatever FastAPI does with app-level dependencies
for _router in (identity_router, admin_console_router, contracts_router, or_router, rules_router, audit_router, drafts_router,
                execution_router, legal_router, assistant_router, insights_router, watch_router,
                dalila_sources_router, legal_assistant_router, study_router, preparation_router,
                evaluation_router,
                activities_router, conversation_router, dalila_conversation_router,
                dalila_map_router, dalila_assistant_router, widget_router, voice_router, importers_router, inference_router):
    app.include_router(_router, dependencies=[Depends(enforce_access)])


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


_readiness = readiness.Readiness(lambda: {n: module_health(n).status for n in MODULES})


@app.get("/ready", tags=["health"])
async def ready() -> JSONResponse:
    """Ready to serve: database, migrations at head, Redis and no module down. Fixed names only, no detail."""
    result = await _readiness.result()
    return JSONResponse(result, status_code=200 if result["ready"] else 503)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")
