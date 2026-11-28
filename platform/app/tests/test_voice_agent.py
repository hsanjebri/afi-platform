"""The voice agent worker command: credentials come from the settings object, none is logged, and the SDK is
imported only when the command runs. The livekit modules here are fakes; the real SDK is never imported."""
import logging
import subprocess
import sys
import types

import pytest
from pydantic import SecretStr

from app import voice_agent
from modules.voice import contract as voice
from modules.voice.settings import VoiceSettings

URL = "wss://example.invalid/marker-url"
KEY = "marker-api-key-4711"
SECRET = "marker-api-secret-9274"


def _settings(**overrides) -> VoiceSettings:
    values = {"livekit_url": URL, "livekit_api_key": SecretStr(KEY), "livekit_api_secret": SecretStr(SECRET)}
    return VoiceSettings(_env_file=None, **{**values, **overrides})


def _fake_sdk(monkeypatch) -> list[dict]:
    started: list[dict] = []

    class WorkerOptions:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def run_app(options):
        started.append(options.kwargs)

    agents = types.ModuleType("livekit.agents")
    agents.WorkerOptions = WorkerOptions  # type: ignore[attr-defined]
    agents.cli = types.SimpleNamespace(run_app=run_app)  # type: ignore[attr-defined]
    package = types.ModuleType("livekit")
    package.agents = agents  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "livekit", package)
    monkeypatch.setitem(sys.modules, "livekit.agents", agents)
    return started


@pytest.fixture(autouse=True)
def _clear_livekit_env(monkeypatch):
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "VOICE_LIVEKIT_URL",
                 "VOICE_LIVEKIT_API_KEY", "VOICE_LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)


def test_worker_gets_settings_credentials_and_logs_none(monkeypatch, caplog, capsys):
    started = _fake_sdk(monkeypatch)
    with caplog.at_level(logging.DEBUG):
        voice_agent.main(_settings())
    assert started == [{"entrypoint_fnc": voice.livekit_entrypoint, "ws_url": URL, "api_key": KEY,
                        "api_secret": SECRET}]
    out = capsys.readouterr()
    for secret in (KEY, SECRET):
        assert secret not in caplog.text and secret not in out.out and secret not in out.err


def test_missing_credentials_exit_2_naming_variables_only(monkeypatch, capsys):
    started = _fake_sdk(monkeypatch)
    with pytest.raises(SystemExit) as raised:
        voice_agent.main(_settings(livekit_api_key=None, livekit_api_secret=None))
    assert raised.value.code == 2
    err = capsys.readouterr().err
    assert "LIVEKIT_API_KEY" in err and "LIVEKIT_API_SECRET" in err and "LIVEKIT_URL" not in err
    assert URL not in err and SECRET not in err
    assert started == []
    with pytest.raises(SystemExit) as raised:
        voice_agent.main(_settings(livekit_url=None))
    assert raised.value.code == 2
    err = capsys.readouterr().err
    assert "LIVEKIT_URL" in err and KEY not in err and SECRET not in err


def test_agent_main_without_sdk_exits_with_message(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "livekit", None)  # an import of livekit now raises ImportError
    monkeypatch.setitem(sys.modules, "livekit.agents", None)
    with pytest.raises(SystemExit) as raised:
        voice_agent.main(_settings())
    assert raised.value.code == 2
    out = capsys.readouterr()
    assert ".[voice]" in out.err
    assert KEY not in out.err and SECRET not in out.err and KEY not in out.out and SECRET not in out.out


def test_main_reads_settings_when_none_given(monkeypatch):
    started = _fake_sdk(monkeypatch)
    monkeypatch.setattr(voice_agent, "get_voice_settings", lambda: _settings())
    voice_agent.main()
    assert started[0]["api_key"] == KEY


def test_importing_agent_module_does_not_import_livekit():
    code = ("import sys, importlib; importlib.import_module('app.voice_agent'); "
            "import app.voice; "
            "sys.exit(1 if any(m == 'livekit' or m.startswith('livekit.') for m in sys.modules) else 0)")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr


def test_package_data_ships_the_voice_table():
    import tomllib
    from pathlib import Path
    data = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["tool"]["setuptools"]["package-data"]["modules.voice"] == ["voices.yaml"]
    assert any(item.startswith("livekit-agents") for item in data["project"]["optional-dependencies"]["voice"])
