from datetime import timedelta

import pytest

from modules.dalila_learning import store
from modules.dalila_learning.contract import ClaimLost, concept_for_zone, lookup
from modules.dalila_learning.tests.learning_helpers import (
    TONIGHT,
    FakeProbe,
    feed,
    install_zones,
    night,
)
from modules.dalila_learning.tests.test_night_run import TODAY


@pytest.fixture(autouse=True)
def _zones(monkeypatch):
    install_zones(monkeypatch)

def test_overlapping_runners_the_later_token_wins():
    feed("lac2", 3, 5)
    inner_report = {}

    def takeover(run_id):                       # a second worker starts while the first one evaluates
        inner_report["inner"] = night(FakeProbe())

    outer = night(FakeProbe(on_score=takeover))
    inner = inner_report["inner"]
    assert (inner.state, inner.published, inner.token) == ("completed", 1, 2)
    assert (outer.state, outer.deferred_reason, outer.published) == ("deferred", "claim_lost", 0)
    assert len(store.store().decisions) == 1 and lookup("lac2") == [concept_for_zone(3)]

def test_a_stale_worker_writes_nothing_after_a_takeover():
    feed("lac2", 3, 5)
    current = store.store()
    outer = night(FakeProbe(on_score=lambda run_id: current.claim(TODAY)))
    assert (outer.state, outer.deferred_reason) == ("deferred", "claim_lost")
    assert current.decisions == [] and lookup("lac2") == []
    assert [s.state for s in current.synonyms.values()] == ["staged"]
    assert current.get_run(TODAY).state == "staged"

def test_every_write_checks_the_token():
    current = store.store()
    token = current.claim(TODAY)
    current.claim(TODAY)
    for call in (lambda: current.save_run(TODAY, token, FakeProbe().baseline(), TONIGHT),
                 lambda: current.stage("r", token, TODAY, [], TONIGHT),
                 lambda: current.reject("r", token, "x", TONIGHT),
                 lambda: current.promote("r", token, TODAY, 10, TONIGHT),
                 lambda: current.complete_run("r", token, 0, 0, TONIGHT),
                 lambda: current.defer_run("r", token, "x", TONIGHT),
                 lambda: current.adopt_run("r", token)):
        with pytest.raises(ClaimLost):
            call()

def test_the_token_grows_on_every_takeover():
    current = store.store()
    assert [current.claim(TODAY + timedelta(days=i)) for i in range(3)] == [1, 2, 3]
