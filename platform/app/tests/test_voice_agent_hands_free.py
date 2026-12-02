"""#91 U8: the worker command registers the hands-free binding before it starts, and leaves the worker options as they
were. The livekit modules are fakes."""
import sys
import types

import pytest
from pydantic import SecretStr

from app import voice_agent
from modules.voice import contract as voice
from modules.voice.settings import VoiceSettings


def _fake_sdk(monkeypatch, on_run=None):
    class WorkerOptions:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    agents = types.ModuleType("livekit.agents")
    agents.WorkerOptions = WorkerOptions  # type: ignore[attr-defined]
    agents.cli = types.SimpleNamespace(run_app=lambda options: on_run and on_run(options))  # type: ignore[attr-defined]
    package = types.ModuleType("livekit")
    package.agents = agents  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "livekit", package)
    monkeypatch.setitem(sys.modules, "livekit.agents", agents)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)


def test_main_registers_the_hands_free_factory_before_the_worker_starts(monkeypatch):
    seen = []
    monkeypatch.setattr(voice, "register_hands_free", lambda factory: seen.append(("registered", factory)))
    _fake_sdk(monkeypatch, on_run=lambda options: seen.append(("run", options.kwargs["entrypoint_fnc"])))
    voice_agent.main(VoiceSettings(_env_file=None, livekit_url="wss://example.invalid", livekit_api_key=SecretStr("k"),
                                   livekit_api_secret=SecretStr("s")))
    assert [kind for kind, _ in seen] == ["registered", "run"]
    assert seen[0][1] is voice_agent.voice_hands_free.hands_free_factory
    assert seen[1][1] is voice.livekit_entrypoint
