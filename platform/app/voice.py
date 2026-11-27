"""Voice entry point (stub): `uvicorn app.voice:app --app-dir platform --port 8001`.

Will host the telephony / WebSocket audio loop for Dalila and Rassed; speech goes through the
voice module, language understanding through inference.
"""
from fastapi import FastAPI

from kernel.health import ModuleHealth
from modules.voice.contract import health as voice_health

app = FastAPI(title="AFI platform voice", version="0.1.0")


@app.get("/health", response_model=ModuleHealth)
def health() -> ModuleHealth:
    return voice_health()
