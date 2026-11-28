"""Audited imports and the Tunis wall clock, on invented text, memory store and recording index."""
from datetime import UTC, date, datetime

import pytest

from kernel.config import get_settings
from modules.audit import contract as audit
from modules.proc_legal import service
from modules.proc_legal.adapters.memory import MemoryCorpusStore
from modules.proc_legal.contract import CorpusUnavailable, LegalSource, SourceArticle, SourceRefused, VersionConflict
from modules.proc_legal.search_index import MemoryIndex


@pytest.fixture
def store():
    return MemoryCorpusStore()


@pytest.fixture
def ix():
    return MemoryIndex()


class SpyStore(MemoryCorpusStore):
    def __init__(self, fail_with=None):
        super().__init__()
        self.writes = 0
        self.fail_with = fail_with

    def write(self, text_id, resolve):
        self.writes += 1
        if self.fail_with is not None:
            raise self.fail_with
        return super().write(text_id, resolve)


def src(version="v1", effective=date(2020, 1, 1), language="fr", text_id="fictif-multi", text="Texte fictif un.",
        articles=None):
    return LegalSource(
        text_id=text_id, title="Texte fictif multi", rank="decree", label="legal", version=version,
        effective_date=effective, language=language, fictitious=True,
        articles=articles or [SourceArticle(key="1", heading="Article 1", text=text)])


def at(monkeypatch, iso: str):
    moment = datetime.fromisoformat(iso).replace(tzinfo=UTC)
    monkeypatch.setattr(service, "_now", lambda: moment)
    return moment


def run(source, store, ix, preamble=0, **kw):
    return service.import_source(source, preamble, store=store, index=ix, **kw)


def events(target):
    return audit.list_events(target=target)


def test_version_effective_today_in_tunis_is_accepted(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    assert run(src(effective=date(2026, 11, 28)), store, ix).status == "imported"


def test_version_effective_tomorrow_is_refused_before_store(monkeypatch, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    spy = SpyStore()
    with pytest.raises(SourceRefused) as info:
        run(src(effective=date(2026, 11, 29)), spy, ix)
    assert info.value.reason == "effective_date_in_future"
    assert spy.writes == 0
    assert spy.states() == []
    assert audit.list_events() == []


@pytest.mark.parametrize("now,effective,accepted", [
    ("2026-11-28T22:59:59", date(2026, 11, 29), False),
    ("2026-11-28T23:00:00", date(2026, 11, 29), True),
    ("2026-11-28T23:00:00", date(2026, 11, 30), False),
])
def test_tunis_midnight_boundary(monkeypatch, store, ix, now, effective, accepted):
    at(monkeypatch, now)
    if accepted:
        assert run(src(effective=effective), store, ix).status == "imported"
    else:
        with pytest.raises(SourceRefused):
            run(src(effective=effective), store, ix)


def test_future_check_ignores_as_of(monkeypatch, store, ix):
    at(monkeypatch, "2026-12-15T10:00:00")
    assert run(src(effective=date(2026, 12, 10)), store, ix).status == "imported"
    monkeypatch.setenv("AS_OF", "2030-01-01")
    get_settings.cache_clear()
    try:
        at(monkeypatch, "2026-11-28T10:00:00")
        with pytest.raises(SourceRefused):
            run(src(version="v2", effective=date(2027, 1, 1)), store, ix)
    finally:
        monkeypatch.delenv("AS_OF")
        get_settings.cache_clear()


def test_future_refusal_keeps_latest_in_force(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    run(src("v1", date(2020, 1, 1)), store, ix)
    with pytest.raises(SourceRefused):
        run(src("v2", date(2026, 11, 29)), store, ix)
    state = store.state("fictif-multi")
    assert list(state.versions) == ["v1"]
    assert service._current_version(state, "fr") == "v1"


def test_clock_read_at_each_import(monkeypatch, store, ix):
    source = src(effective=date(2026, 12, 1))
    at(monkeypatch, "2026-11-28T10:00:00")
    with pytest.raises(SourceRefused):
        run(source, store, ix)
    at(monkeypatch, "2026-12-01T10:00:00")
    assert run(source, store, ix).status == "imported"


def test_import_writes_one_audit_entry(monkeypatch, store, ix):
    moment = at(monkeypatch, "2026-11-28T10:00:00")
    run(src(), store, ix, preamble=7)
    found = events("legal:fictif-multi:v1:fr")
    assert len(found) == 1
    e = found[0]
    assert e.dedupe_key == "proc_legal.import:fictif-multi:v1:fr"
    assert e.actor == e.actor_kind == "system"
    assert e.module == "proc_legal" and e.action == "proc_legal.version_imported"
    assert e.at == moment
    assert e.details == {"articles": 1, "preamble_chars": 7}
    assert all(type(v) is int for v in e.details.values())


def test_import_by_operator_records_operator(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    run(src(), store, ix, actor="operateur-test")
    e = events("legal:fictif-multi:v1:fr")[0]
    assert e.actor == "operateur-test" and e.actor_kind == "user"


def test_reimport_writes_no_new_audit_entry(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    run(src(), store, ix, actor="premier")
    first = events("legal:fictif-multi:v1:fr")
    again = run(src(), store, ix, actor="second")
    assert again.status == "unchanged"
    after = events("legal:fictif-multi:v1:fr")
    assert len(after) == 1 and after[0].id == first[0].id and after[0].actor == "premier"


def test_each_language_has_its_own_entry(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    run(src(language="fr"), store, ix)
    run(src(language="ar"), store, ix)
    keys = {e.dedupe_key for e in audit.list_events()}
    assert keys == {"proc_legal.import:fictif-multi:v1:fr", "proc_legal.import:fictif-multi:v1:ar"}


@pytest.mark.parametrize("case", ["future", "conflict", "unavailable"])
def test_refused_imports_write_no_audit_entry(monkeypatch, ix, case):
    at(monkeypatch, "2026-11-28T10:00:00")
    spy = SpyStore(CorpusUnavailable("OperationalError") if case == "unavailable" else None)
    if case == "conflict":
        run(src(), spy, ix)
        before = len(audit.list_events())
        with pytest.raises(VersionConflict):
            run(src(text="Autre texte fictif."), spy, ix)
        assert len(audit.list_events()) == before
        return
    with pytest.raises(SourceRefused if case == "future" else CorpusUnavailable):
        run(src(effective=date(2026, 11, 29) if case == "future" else date(2020, 1, 1)), spy, ix)
    assert audit.list_events() == []


def test_audit_failure_after_commit_keeps_version_and_rerun_completes(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    real = service.audit.record

    def fail(event):
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")

    monkeypatch.setattr(service.audit, "record", fail)
    with pytest.raises(audit.AuditWriteFailed):
        run(src(), store, ix)
    assert [t.text_id for t in store.states()] == ["fictif-multi"]
    assert audit.list_events() == []
    monkeypatch.setattr(service.audit, "record", real)
    assert run(src(), store, ix).status == "unchanged"
    assert len(events("legal:fictif-multi:v1:fr")) == 1


@pytest.mark.parametrize("actor", ["", "   ", "a\x00b", "\ud800", "x" * 201])
def test_invalid_actor_refused_before_store(ix, actor):
    spy = SpyStore()
    with pytest.raises(ValueError) as info:
        run(src(), spy, ix, actor=actor)
    assert spy.writes == 0
    assert str(info.value) == "invalid_actor"


def test_actor_at_limit_is_accepted(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    assert run(src(), store, ix, actor="x" * 200).status == "imported"


def test_dedupe_key_fits_audit_limit(monkeypatch, store, ix):
    at(monkeypatch, "2026-11-28T10:00:00")
    tid, ver = "t" * 64, "v" * 64
    run(src(version=ver, text_id=tid), store, ix)
    e = events(f"legal:{tid}:{ver}:fr")[0]
    assert len(e.dedupe_key) == 150
