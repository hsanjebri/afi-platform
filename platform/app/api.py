"""FastAPI entry point: `uvicorn app.api:app --app-dir platform`. Routers come from modules."""
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from modules.proc_contracts.adapters.http import router as contracts_router
from modules.proc_or.adapters.http import router as or_router
from modules.proc_rules.adapters.http import router as rules_router

app = FastAPI(title="Rassed API", version="0.1.0",
              description="AFI procurement co-pilot. Computations only: humans decide (BF18).")
app.include_router(contracts_router)
app.include_router(or_router)
app.include_router(rules_router)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
