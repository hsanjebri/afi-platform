from fastapi.testclient import TestClient

from app.voice import app as voice_app
from app.worker import celery, ping


def test_voice_entry_point_health():
    body = TestClient(voice_app).get("/health").json()
    assert body["module"] == "voice" and body["status"] == "stub"


def test_worker_has_ping_task():
    assert "platform.ping" in celery.tasks
    assert ping.run() == "pong"  # run the task body in-process, no broker needed
