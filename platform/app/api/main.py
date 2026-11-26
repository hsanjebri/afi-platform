"""FastAPI entry point. Module routers are mounted here; no business logic."""
from fastapi import FastAPI

app = FastAPI(title="Rassed API", version="0.1.0")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
