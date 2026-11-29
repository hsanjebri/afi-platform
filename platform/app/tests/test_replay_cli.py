"""The replay CLI prints numbers and digests, saves the report by default and refuses an empty replay."""
import json
import re
from pathlib import Path

import pytest

from app import replay as cli
from kernel.config import InferenceSettings, Settings, get_settings
from modules.inference import reports
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.contract import GenerateRequest, generate
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

PROMPT = "PROMPT-SECRET-99 about the delay of 120 days"


@pytest.fixture
def env(tmp_path, monkeypatch):
    out = tmp_path / "reports"
    monkeypatch.setenv("INFERENCE_REPLAY_REPORTS_DIR", str(out))
    get_settings.cache_clear()
    registry = write_registry(tmp_path, [fake_model("fake.a")],
                              [{"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a"}])
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=registry, allow_fake=True, meter="off", cache_enabled=False,
        recording_store="memory"))
    rt = build_runtime(settings, adapters={"fake": FakeAdapter()})

    class Env:
        runtime, reports_dir, registry_path = rt, out, registry
        texts: list[str] = []

        def record(self, count=2):
            with use_runtime(rt):
                for _ in range(count):
                    self.texts.append(generate(GenerateRequest(
                        task="proc.gen", messages=[{"role": "user", "content": PROMPT, "level": "internal"}])).text)
                assert rt.recorder.flush(5)

        def run(self, *argv):
            with use_runtime(rt):
                return cli.main(list(argv))

    yield Env()
    shutdown(rt, timeout_s=0.5)
    get_settings.cache_clear()


def test_cli_prints_counts_and_digest_only(env, capsys):
    env.record()
    assert env.run("--no-save") == 0
    out = capsys.readouterr().out
    digest = reports.registry_sha256(env.registry_path)[:12]
    assert "recordings=2" in out and f"candidate={digest}" in out and "spend_unknown=0" in out
    assert re.search(r"^numbers=\d+/\d+$", out, re.MULTILINE) and "agreement=1.000" in out
    assert "PROMPT-SECRET" not in out and not any(text in out for text in env.texts)


def test_cli_json_has_no_text(env, capsys):
    env.record()
    assert env.run("--json", "--no-save") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["recordings"] == 2 and len(data["rows"]) == 2
    assert "PROMPT-SECRET" not in json.dumps(data) and not any(t in json.dumps(data) for t in env.texts)


def test_cli_saves_report_by_default(env, capsys):
    env.record()
    assert env.run() == 0
    (saved,) = sorted(env.reports_dir.glob("*.json"))
    assert saved.name.startswith("0001-") and json.loads(saved.read_text())["recordings"] == 2
    assert env.run() == 0
    assert [p.name[:4] for p in sorted(env.reports_dir.glob("*.json"))] == ["0001", "0002"]


def test_cli_no_save_writes_nothing(env, capsys):
    env.record()
    assert env.run("--no-save") == 0
    assert not env.reports_dir.exists() or list(env.reports_dir.iterdir()) == []


def test_cli_exits_two_without_recordings(env, capsys):
    assert env.run() == 2
    assert "no recordings" in capsys.readouterr().out
    assert not env.reports_dir.exists() or list(env.reports_dir.iterdir()) == []


def test_baseline_report_is_in_the_chain():
    chain = reports.read_reports(Path(__file__).resolve().parents[2] / "reports" / "replay")
    assert chain and chain[0].seq == 1 and reports.chain_gap(chain) is None
    assert chain[0].recordings == len(chain[0].rows)  # an empty baseline says so: recordings 0, no rows
