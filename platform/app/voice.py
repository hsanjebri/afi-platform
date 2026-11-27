"""Voice entry point (stub): `uvicorn app.voice:app --app-dir platform --port 8001`.

Will host the telephony / WebSocket audio loop for Dalila and Rassed; speech goes through the
voice module, language understanding through inference.
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.bus import connected
from kernel.health import ModuleHealth
from modules.voice.contract import health as voice_health

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    with connected("voice", consume=True):
        yield


app = FastAPI(title="AFI platform voice", version="0.1.0", lifespan=lifespan)


@app.get("/health", response_model=ModuleHealth)
def health() -> ModuleHealth:
    return voice_health()
