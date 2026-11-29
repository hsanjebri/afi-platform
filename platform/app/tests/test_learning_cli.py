"""`python -m app.learning`: run (0 completed, 1 deferred, 2 usage) and undo (0, 1 unknown, 2 usage)."""
import json

import pytest

from app.learning.__main__ import main
from modules.dalila_learning import store
from modules.dalila_learning.contract import ProbeUnavailable
from modules.dalila_learning.tests.learning_helpers import FakeProbe, feed, install_zones


@pytest.fixture(autouse=True)
def _world(monkeypatch):
    store.reset()
    install_zones(monkeypatch)
    yield
    store.reset()


def use_probe(monkeypatch, probe):
    seen = []

    def from_sets(root):
        seen.append(root)
        return probe

    monkeypatch.setattr("app.learning.__main__.DalilaMappingProbe.from_sets", from_sets)
    return seen


def test_cli_run_reports_completed(monkeypatch, capsys):
    feed("lac2", 3, 5)
    use_probe(monkeypatch, FakeProbe())
    assert main(["run", "--date", "2026-11-29", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["state"], report["published"], report["date"]) == ("completed", 1, "2026-11-29")
    assert main(["run", "--date", "2026-11-29"]) == 0
    assert "déjà faite" in capsys.readouterr().out


def test_cli_run_reports_deferred_with_exit_one(monkeypatch, capsys):
    feed("lac2", 3, 5)
    use_probe(monkeypatch, FakeProbe(baseline_error=ProbeUnavailable()))
    assert main(["run", "--date", "2026-11-29"]) == 1
    assert "différée" in capsys.readouterr().out
    assert store.store().published() == {}


def test_cli_run_builds_the_probe_from_the_sets_folder(monkeypatch, tmp_path):
    seen = use_probe(monkeypatch, FakeProbe())
    assert main(["run", "--date", "2026-11-29", "--sets", str(tmp_path)]) == 0
    assert [str(path) for path in seen] == [str(tmp_path)]


def test_cli_undo_takes_by_and_exits_zero(monkeypatch, capsys):
    feed("lac2", 3, 5)
    use_probe(monkeypatch, FakeProbe())
    main(["run", "--date", "2026-11-29"])
    capsys.readouterr()
    assert main(["undo", "lac2", "--by", "chef de service"]) == 0
    assert "annulé" in capsys.readouterr().out
    assert store.store().published() == {}


def test_cli_undo_unknown_term_exits_one(capsys):
    assert main(["undo", "jamais-appris", "--by", "chef de service"]) == 1


@pytest.mark.parametrize("argv", [
    [], ["undo", "lac2"], ["undo", "--by", "x"], ["run", "--date", "29/11/2026"], ["run", "--date"],
    ["frobnicate"], ["undo", "lac2", "--by", "   "],
])
def test_cli_bad_arguments_exit_two(argv, capsys):
    assert main(argv) == 2
