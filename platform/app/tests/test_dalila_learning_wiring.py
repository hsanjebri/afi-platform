"""Wiring of the learning night: beat entry and time, task and CLI with the real evaluator, deferral on a broken one."""
import json
from datetime import date, datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

import app.dalila_learning_night as night
import app.evaluation.dalila_score as dalila_score
import app.worker as worker
from app.evaluation.dalila_score import dalila_accuracy
from modules.dalila_learning import contract

TASK = "dalila_learning.night_run"


def _report(status: str) -> contract.NightReport:
    return contract.NightReport(run_date=date(2026, 11, 30), status=status)


def test_beat_runs_night_at_default_tunis_time():
    entry = worker.celery.conf.beat_schedule["dalila-learning-nightly"]
    assert entry["task"] == TASK
    assert entry["schedule"].hour == {3} and entry["schedule"].minute == {15}
    assert worker.celery.conf.timezone == "Africa/Tunis"
    assert sum(e["task"] == TASK for e in worker.celery.conf.beat_schedule.values()) == 1
    assert TASK in worker.celery.tasks


def test_beat_time_follows_settings(monkeypatch):
    from modules.dalila_learning.settings import get_dalila_learning_settings
    monkeypatch.setenv("DALILA_LEARNING_NIGHT_HOUR", "4")
    monkeypatch.setenv("DALILA_LEARNING_NIGHT_MINUTE", "40")
    get_dalila_learning_settings.cache_clear()
    try:
        assert contract.night_schedule() == (4, 40)
    finally:
        monkeypatch.undo()
        get_dalila_learning_settings.cache_clear()


def test_task_passes_the_real_evaluator(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(contract, "run_night", lambda **kw: calls.append(kw) or _report("completed"))
    result = worker.night_run()
    assert len(calls) == 1 and calls[0]["evaluate"] is dalila_accuracy
    assert result["status"] == "completed" and result["run_date"] == "2026-11-30"


def test_cli_passes_the_real_evaluator_and_prints_the_report(monkeypatch, capsys):
    calls: list[dict] = []
    monkeypatch.setattr(contract, "run_night", lambda **kw: calls.append(kw) or _report("completed"))
    assert night.main(["run"]) == 0
    assert len(calls) == 1 and calls[0]["evaluate"] is dalila_accuracy
    assert json.loads(capsys.readouterr().out)["status"] == "completed"


def test_run_forwards_now(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(contract, "run_night", lambda **kw: calls.append(kw) or _report("completed"))
    moment = datetime(2026, 11, 30, 3, 15, tzinfo=ZoneInfo("Africa/Tunis"))
    night.run(now=moment)
    assert calls[0]["now"] == moment


@pytest.mark.parametrize(("status", "code"), [
    ("completed", 0), ("already_ran", 0), ("deferred", 1), ("failed", 1), ("skipped_running", 1),
])
def test_cli_exit_codes(monkeypatch, capsys, status, code):
    monkeypatch.setattr(contract, "run_night", lambda **kw: _report(status))
    assert night.main(["run"]) == code


@pytest.mark.parametrize("argv", [[], ["other"], ["run", "extra"]])
def test_cli_usage_error(monkeypatch, argv):
    monkeypatch.setattr(contract, "run_night", lambda **kw: pytest.fail("must not run"))
    assert night.main(argv) == 2


def test_accuracy_is_a_fraction_on_committed_sets():
    score = dalila_accuracy({})
    assert isinstance(score, Fraction) and 0 <= score <= 1


def test_accuracy_is_none_when_the_loader_raises(monkeypatch):
    def broken():
        raise ValueError("broken set")
    monkeypatch.setattr(dalila_score, "load_all", broken)
    assert dalila_accuracy({}) is None


def test_broken_evaluator_defers_the_night_and_publishes_nothing(monkeypatch):
    from modules.dalila_learning import night as learning_night, store as learning_store
    tunis = ZoneInfo("Africa/Tunis")
    now = datetime(2026, 11, 30, 3, 15, tzinfo=tunis)
    ariana = contract.ConceptRef(kind="governorate", code=1)
    ports = learning_night.NightPorts(
        labels=lambda: {ariana: ["Ariana"]}, ontology_match=lambda term: [], zone_iri=lambda code: None)
    learning_store.reset()
    try:
        for i in range(5):
            day = date(2026, 11, 28 + i % 2)
            at = datetime(day.year, day.month, day.day, 12, 0, tzinfo=tunis)
            assert learning_store.store().add_evidence("sfa9s", ariana, f"{i:032x}", at, day)
        # the real night, with the ports that need no ontology: only the evaluator is the entry point's own

        def real_night(**kw):
            return learning_night.run_night(ports=ports, **kw)
        monkeypatch.setattr(contract, "run_night", real_night)

        def broken():
            raise ValueError("broken set")
        monkeypatch.setattr(dalila_score, "load_all", broken)
        report = night.run(now=now)
        assert report.status == "deferred" and report.published == 0
        assert contract.published_synonyms() == {}
        monkeypatch.undo()                                  # the evaluator works again: the next night publishes
        monkeypatch.setattr(contract, "run_night", real_night)
        again = night.run(now=now)
        assert again.status == "completed" and again.published == 1
        assert contract.published_synonyms() == {"sfa9s": ariana}
    finally:
        contract.use_clock(None)
        learning_store.reset()
