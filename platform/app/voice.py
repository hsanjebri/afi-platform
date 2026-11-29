"""Voice entry point: `uvicorn app.voice:app --app-dir platform --port 8001`.

Serves the voice module's health and keeps the event bus connection. The audio loop itself runs in the LiveKit
agent worker (`python -m app.voice_agent start`, see app/voice_agent.py); speech goes through the voice module,
which calls inference by task name.
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.bus import connected
from kernel.health import ModuleHealth
from kernel.telemetry import configure_telemetry
from kernel.telemetry.asgi import TelemetryMiddleware, fastapi_kwargs
from modules.voice.contract import health as voice_health

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_telemetry("voice")  # after the server built its own logging config
    with connected("voice", consume=True):
        yield


app = FastAPI(title="AFI platform voice", version="0.1.0", lifespan=lifespan, **fastapi_kwargs())
app.add_middleware(TelemetryMiddleware, service="voice")


@app.get("/health", response_model=ModuleHealth)
def health() -> ModuleHealth:
    return voice_health()
