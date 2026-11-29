"""The module CLI: list and undo, exit codes, and nothing personal in the output."""
from datetime import date, datetime, timedelta, timezone

import pytest

from modules.audit import contract as audit
from modules.dalila_learning import __main__ as cli
from modules.dalila_learning import contract, outbox, store as store_module
from modules.dalila_learning.store import NewRecord

CONCEPT = contract.ConceptRef(kind="zone", code=3)
AT = datetime(2026, 11, 29, 3, 15, tzinfo=timezone.utc)


class Trail:
    def __init__(self):
        self.fail = False

    def __call__(self, event):
        audit.check_event(event)
        if self.fail:
            raise RuntimeError("audit down")
        return event


@pytest.fixture
def trail(monkeypatch):
    t = Trail()
    real = outbox.flush
    monkeypatch.setattr(audit, "record", t)
    monkeypatch.setattr(outbox, "flush", lambda store, record=None: real(store, t))
    return t


@pytest.fixture(autouse=True)
def _fresh_store():
    store_module.reset()
    yield
    store_module.reset()


def _stage(term: str, publish: bool) -> int:
    learning = store_module.store()
    claim = learning.claim(date(2026, 11, 29), AT, timedelta(minutes=60))
    learning.stage(claim, [NewRecord(term, CONCEPT, 5, 2, "5/5")], [], [], "1/1")
    if publish:
        learning.settle(claim, True, 10, [])
    learning.release(claim)
    return learning.live()[term].id if not publish else learning.published()[term].id


def test_undo_without_by_exits_2(trail, capsys):
    sid = _stage("tounes", True)
    assert cli.main(["undo", str(sid)]) == 2
    assert "tounes" in contract.published_synonyms()


def test_run_night_is_not_a_command(trail):
    assert cli.main(["run-night"]) == 2


def test_unknown_id_exits_2(trail, capsys):
    assert cli.main(["undo", "999", "--by", "sami"]) == 2
    assert "Refusé : SynonymNotFound" in capsys.readouterr().err


def test_staged_id_exits_2(trail, capsys):
    sid = _stage("tounes", False)
    assert cli.main(["undo", str(sid), "--by", "sami"]) == 2
    assert "Refusé : NotPublished" in capsys.readouterr().err


@pytest.mark.parametrize("by", ["", "   ", "a\x07b", "a​b", "x" * 101])
def test_invalid_actor_exits_2(trail, capsys, by):
    sid = _stage("tounes", True)
    assert cli.main(["undo", str(sid), "--by", by]) == 2
    assert "tounes" in contract.published_synonyms()


def test_actor_at_100_characters_is_accepted(trail):
    sid = _stage("tounes", True)
    assert cli.main(["undo", str(sid), "--by", "x" * 100]) == 0
    assert contract.published_synonyms() == {}


def test_happy_path_exits_0_and_term_is_gone(trail, capsys):
    sid = _stage("tounes", True)
    assert cli.main(["undo", str(sid), "--by", "sami"]) == 0
    assert contract.published_synonyms() == {}
    assert "sami" not in capsys.readouterr().out


def test_audit_down_exits_1_and_withdrawal_stands(trail, capsys):
    sid = _stage("tounes", True)
    trail.fail = True
    assert cli.main(["undo", str(sid), "--by", "sami"]) == 1
    assert "audit" in capsys.readouterr().err
    assert contract.published_synonyms() == {}


def test_list_filters_by_status_and_shows_no_actor(trail, capsys):
    published = _stage("tounes", True)
    _stage("sfax", False)
    assert cli.main(["list", "--status", "published"]) == 0
    out = capsys.readouterr().out
    assert "tounes" in out and "sfax" not in out and "zone:3" in out and "published" in out
    cli.main(["undo", str(published), "--by", "sami"])
    capsys.readouterr()
    assert cli.main(["list", "--status", "withdrawn"]) == 0
    out = capsys.readouterr().out
    assert "tounes" in out and "sami" not in out
    assert cli.main(["list", "--status", "bogus"]) == 2
    assert cli.main(["list"]) == 0
