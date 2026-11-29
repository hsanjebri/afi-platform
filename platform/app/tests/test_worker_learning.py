"""The worker registers the learning loop's night task and its schedule."""
from celery.schedules import crontab

from app.worker import celery, learning_night_run
from modules.dalila_learning import store
from modules.dalila_learning.settings import get_learning_settings
from modules.dalila_learning.tests.learning_helpers import FakeProbe, feed, install_zones


def test_the_worker_registers_the_night_task_and_its_schedule():
    assert "dalila_learning.night_run" in celery.tasks
    entry = celery.conf.beat_schedule["dalila-learning-night"]
    settings = get_learning_settings()
    assert entry["task"] == "dalila_learning.night_run"
    assert entry["schedule"] == crontab(hour=settings.hour, minute=settings.minute)
    assert celery.conf.timezone == "Africa/Tunis"


def test_the_task_runs_the_night_with_the_dalila_probe(monkeypatch):
    store.reset()
    install_zones(monkeypatch)
    feed("lac2", 3, 5)
    monkeypatch.setattr("app.learning.probe.DalilaMappingProbe.from_sets", classmethod(lambda cls: FakeProbe()))
    report = learning_night_run()
    assert report["state"] == "completed" and report["published"] == 1 and isinstance(report["date"], str)
    store.reset()
