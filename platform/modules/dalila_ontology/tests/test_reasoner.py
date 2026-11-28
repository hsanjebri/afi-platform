"""The reasoner wrapper, against fake child processes (no Java)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef

from modules.dalila_ontology import reasoner
from modules.dalila_ontology.contract import ReasonerUnavailable


def _graph() -> Graph:
    g = Graph()
    g.add((URIRef("http://example.test/a"), URIRef("http://example.test/p"), Literal("x")))
    return g


def _child(tmp_path: Path, body: str) -> list[str]:
    script = tmp_path / "fake_child.py"
    script.write_text(body, encoding="utf-8")
    return [sys.executable, str(script)]


def _run(argv: list[str], timeout_s: float = 10):
    return reasoner.check_consistency(_graph(), timeout_s=timeout_s, memory_mb=64, child_argv=argv)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except OSError:
        return False
    return state != "Z"


def test_consistent_child(tmp_path):
    report = _run(_child(tmp_path, 'print(\'{"consistent": true}\')'))
    assert report.consistent is True
    assert report.reasoner == "hermit"
    assert report.seconds >= 0


def test_inconsistent_child(tmp_path):
    report = _run(_child(tmp_path, 'print(\'{"consistent": false}\')'))
    assert report.consistent is False


@pytest.mark.parametrize(
    "text", ["hello", "", '{"consistent": "yes"}', '{"consistent": true, "x": 1}', "[true]", '{"consistent": 1}']
)
def test_garbage_output_is_crashed(tmp_path, text):
    with pytest.raises(ReasonerUnavailable) as err:
        _run(_child(tmp_path, f"print({text!r})"))
    assert err.value.reason == "crashed"


def test_non_zero_exit_is_crashed(tmp_path):
    body = 'import sys\nprint(\'{"consistent": true}\')\nsys.exit(3)'
    with pytest.raises(ReasonerUnavailable) as err:
        _run(_child(tmp_path, body))
    assert err.value.reason == "crashed"


def test_missing_java_raises_before_starting(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)

    def boom(*args, **kwargs):
        raise AssertionError("a child was started")

    monkeypatch.setattr(subprocess, "Popen", boom)
    with pytest.raises(ReasonerUnavailable) as err:
        reasoner.check_consistency(_graph(), timeout_s=5, memory_mb=64)
    assert err.value.reason == "java_missing"


def test_timeout_kills_child(tmp_path):
    pids = tmp_path / "pids.txt"
    body = (
        "import subprocess, sys, time, os\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{g.pid}}')\n"
        "time.sleep(30)\n"
    )
    argv = _child(tmp_path, body)
    started = time.monotonic()
    with pytest.raises(ReasonerUnavailable) as err:
        _run(argv, timeout_s=0.5)
    assert err.value.reason == "timeout"
    assert time.monotonic() - started < 15
    child_pid, grandchild_pid = (int(p) for p in pids.read_text().split())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and (_alive(child_pid) or _alive(grandchild_pid)):
        time.sleep(0.05)
    assert not _alive(child_pid)
    assert not _alive(grandchild_pid)


def test_child_receives_ntriples_file_and_memory(tmp_path):
    record = tmp_path / "record.json"
    body = (
        "import json, sys\n"
        "data = open(sys.argv[1], encoding='utf-8').read()\n"
        f"json.dump({{'argc': len(sys.argv), 'data': data, 'memory': sys.argv[2]}}, open({str(record)!r}, 'w'))\n"
        "print('{\"consistent\": true}')\n"
    )
    _run(_child(tmp_path, body))
    seen = json.loads(record.read_text())
    assert seen["argc"] == 3
    assert seen["memory"] == "64"
    assert seen["data"].strip() == '<http://example.test/a> <http://example.test/p> "x" .'
