"""dalila_sources store: memory and SQL stores share one set of cases; the SQL-only cases cover the engine, the
migration and the transactions."""
import logging
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from alembic import command

from kernel import migrations
from kernel.db import db_available
from kernel.migrations import owners
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_sources.adapters import sql as sql_adapter
from modules.dalila_sources.adapters.sql import SqlSourcesStore, make_engine
from modules.dalila_sources.contract import DecisionConflict, DocumentNotFound, GateFinding, RunItem, SourceSpec
from modules.dalila_sources.store import DocumentExists, MemorySourcesStore

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
H1, H2, H3 = "a" * 64, "b" * 64, "c" * 64
needs_db = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]
sql_only = pytest.mark.parametrize("store_kind", [pytest.param("sql", marks=needs_db)])


def at(minutes: int = 0) -> datetime:
    return T0 + timedelta(minutes=minutes)


def spec(sid="alpha", url="https://example.org/a", title="Alpha", kind="html", level="public") -> SourceSpec:
    return SourceSpec(id=sid, url=url, kind=kind, title=title, level=level)


@pytest.fixture
def migrated_url():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield url
        finally:
            eng.dispose()


@pytest.fixture(params=["memory", pytest.param("sql", marks=needs_db)])
def store(request):
    if request.param == "memory":
        yield MemorySourcesStore()
        return
    with temporary_database() as url:
        eng = guarded_engine(url)
        migrations.upgrade(engine=eng)
        eng.dispose()
        engine = make_engine(url)
        try:
            yield SqlSourcesStore(engine)
        finally:
            engine.dispose()


@pytest.fixture
def sql_store(migrated_url):
    engine = make_engine(migrated_url)
    try:
        yield SqlSourcesStore(engine)
    finally:
        engine.dispose()


def add_doc(store, sid="alpha", body=H1, state="ready", findings=(), text="Texte invente.", **over) -> str:
    kwargs = dict(source_id=sid, fetched_url="https://example.org/a", body_sha256=body, content_sha256=H3,
                  text=text, source_text=None, fetched_at=at(), final_url="https://example.org/a",
                  gate_version="1", findings=list(findings), state=state,
                  open_findings=[f.code for f in findings] if state == "flagged" else [])
    kwargs.update(over)
    return store.insert_document(**kwargs)


def flagged_current(store, sid="alpha", body=H1) -> str:
    """A source with a flagged current document, as the reader leaves it before a person decides."""
    store.upsert_sources([spec(sid)], at())
    doc = add_doc(store, sid, body, "flagged", [GateFinding(code="instruction", part="visible", count=1)])
    store.set_current(sid, doc)
    return doc


def indexed_source(store, sid="alpha", body=H1) -> str:
    """A source whose ready document is current and held by retrieval."""
    store.upsert_sources([spec(sid)], at())
    doc = add_doc(store, sid, body)
    store.set_current(sid, doc)
    store.mark_index_attempt(sid)
    store.mark_indexed(sid, doc, "f" * 64, at())
    return doc


def audit_id(detail, source):
    return "audit-1"


# ---- sources ----------------------------------------------------------------------------------------------------

def test_upsert_and_deactivate_missing(store):
    store.upsert_sources([spec("alpha"), spec("beta", "https://example.org/b", "Beta", "pdf", "internal")], at())
    assert [s.id for s in store.list_sources()] == ["alpha", "beta"]
    beta = store.get_source("beta")
    assert (beta.kind, beta.level, beta.title, beta.active, beta.retrieval_state) == \
        ("pdf", "internal", "Beta", True, "absent")
    store.upsert_sources([spec("alpha", title="Alpha 2", kind="pdf", level="internal")], at(1))
    alpha = store.get_source("alpha")
    assert (alpha.title, alpha.kind, alpha.level) == ("Alpha 2", "pdf", "internal")
    assert store.deactivate_missing(["alpha"], at(2)) == ["beta"]
    assert store.get_source("beta").active is False and store.get_source("alpha").active is True
    assert store.deactivate_missing(["alpha"], at(3)) == []  # already inactive: not reported again
    store.upsert_sources([spec("beta", "https://example.org/b", "Beta")], at(4))
    assert store.get_source("beta").active is True
    assert store.get_source("missing") is None
    assert store.deactivate_missing([], at(5)) == ["alpha", "beta"]


def test_deactivate_marks_withdrawal_pending(store):
    indexed_source(store, "alpha")
    store.upsert_sources([spec("beta", "https://example.org/b")], at())
    assert store.deactivate_missing([], at(1)) == ["alpha", "beta"]
    assert store.get_source("alpha").retrieval_state == "withdrawal_pending"
    assert store.get_source("beta").retrieval_state == "absent"  # nothing held, nothing to withdraw


def test_url_change_clears_current_and_marks_pending(store):
    doc = indexed_source(store)
    store.upsert_sources([spec(url="https://example.org/moved")], at(1))
    src = store.get_source("alpha")
    assert src.url == "https://example.org/moved"
    assert src.current_document_id is None
    assert src.retrieval_state == "withdrawal_pending"
    assert store.get_document(doc).current is False


def test_url_change_on_absent_source_stays_absent(store):
    store.upsert_sources([spec()], at())
    store.set_current("alpha", add_doc(store))
    store.upsert_sources([spec(url="https://example.org/moved")], at(1))
    src = store.get_source("alpha")
    assert src.current_document_id is None and src.retrieval_state == "absent"


def test_same_url_keeps_current_document(store):
    doc = indexed_source(store)
    store.upsert_sources([spec(title="Autre titre")], at(1))
    src = store.get_source("alpha")
    assert src.current_document_id == doc and src.retrieval_state == "present"


def test_set_current_marks_withdrawal_pending_atomically(store):
    ready = indexed_source(store)
    flagged = add_doc(store, body=H2, state="flagged", findings=[GateFinding(code="x", part="source", count=2)])
    store.set_current("alpha", flagged)
    src = store.get_source("alpha")
    assert (src.current_document_id, src.retrieval_state) == (flagged, "withdrawal_pending")
    # a ready document, a rejected one and None, each from a fresh "present" state
    for target, expected in ((ready, "present"), (None, "withdrawal_pending")):
        store.mark_absent("alpha")
        store.mark_index_attempt("alpha")
        store.set_current("alpha", target)
        assert store.get_source("alpha").retrieval_state == expected
    rejected = add_doc(store, body=H3, state="rejected")
    store.mark_absent("alpha")
    store.mark_index_attempt("alpha")
    store.set_current("alpha", rejected)
    assert store.get_source("alpha").retrieval_state == "withdrawal_pending"


def test_set_current_rejects_foreign_or_unknown_document(store):
    store.upsert_sources([spec("alpha"), spec("beta", "https://example.org/b")], at())
    other = add_doc(store, "beta")
    with pytest.raises(ValueError):
        store.set_current("alpha", other)
    with pytest.raises(KeyError):
        store.set_current("nope", None)


def test_set_version_state_withdraws_when_current_stops_being_ready(store):
    doc = indexed_source(store)
    finding = GateFinding(code="instruction", part="visible", count=1)
    store.set_version_state(doc, "flagged", [finding, finding], "2", "source text")
    detail = store.get_document(doc)
    assert (detail.state, detail.gate_version, detail.source_text) == ("flagged", "2", "source text")
    assert detail.open_findings == ["instruction"] and detail.findings == [finding, finding]
    assert store.get_source("alpha").retrieval_state == "withdrawal_pending"
    store.set_version_state(doc, "ready", [], "2", None)  # None keeps the stored source text
    detail = store.get_document(doc)
    assert detail.state == "ready" and detail.source_text == "source text" and detail.open_findings == []


def test_pending_withdrawal_persists_until_confirmed(store):
    doc = indexed_source(store)
    store.mark_withdrawal_pending("alpha")
    ready = add_doc(store, body=H2)
    steps = [
        lambda: store.record_outcome("alpha", "fetched", None, "none", 200, at(1)),
        lambda: store.upsert_sources([spec(title="Autre")], at(1)),
        lambda: store.set_current("alpha", ready),
        lambda: store.set_current("alpha", doc),
        lambda: store.mark_index_attempt("alpha"),
        lambda: store.mark_indexed("alpha", doc, "e" * 64, at(2)),
        lambda: store.mark_blocked("alpha", H1),
        lambda: store.mark_withdrawal_pending("alpha"),
    ]
    for step in steps:
        step()
        assert store.get_source("alpha").retrieval_state == "withdrawal_pending"
        assert [s.id for s in store.pending_withdrawals()] == ["alpha"]
    store.mark_absent("alpha")
    assert store.get_source("alpha").retrieval_state == "absent" and store.pending_withdrawals() == []


def test_bookkeeping_is_written_before_and_after_the_index_call(store):
    store.upsert_sources([spec()], at())
    doc = add_doc(store)
    store.set_current("alpha", doc)
    assert store.get_index_state("alpha").retrieval_state == "absent"
    store.mark_index_attempt("alpha")
    state = store.get_index_state("alpha")
    assert (state.retrieval_state, state.indexed_fingerprint) == ("present", None)
    store.mark_indexed("alpha", doc, "f" * 64, at(1))
    state = store.get_index_state("alpha")
    assert (state.retrieval_state, state.indexed_fingerprint, state.indexed_document_id) == ("present", "f" * 64, doc)
    src = store.get_source("alpha")
    assert src.indexed_document_id == doc and src.indexed_at == at(1)
    assert store.get_document(doc).in_retrieval is True
    store.mark_index_attempt("alpha")  # a re-index in progress: the old fingerprint no longer vouches
    assert store.get_index_state("alpha").indexed_fingerprint is None
    store.mark_blocked("alpha", H2)
    assert store.get_index_state("alpha").blocked_fingerprint == H2
    store.mark_blocked("alpha", None)
    assert store.get_index_state("alpha").blocked_fingerprint is None
    store.mark_absent("alpha")
    state = store.get_index_state("alpha")
    assert (state.retrieval_state, state.indexed_fingerprint, state.indexed_document_id) == ("absent", None, None)
    assert store.get_document(doc).in_retrieval is False
    assert store.get_index_state("nope") is None
    with pytest.raises(KeyError):
        store.mark_index_attempt("nope")


def test_sources_needing_reconcile(store):
    store.upsert_sources([spec("a1", "https://example.org/1"), spec("a2", "https://example.org/2"),
                          spec("a3", "https://example.org/3")], at())
    indexed_source(store, "a4")
    store.deactivate_missing(["a1", "a2"], at(1))  # a3 absent+inactive, a4 pending+inactive
    assert [s.id for s in store.sources_needing_reconcile()] == ["a1", "a2", "a4"]
    store.mark_absent("a4")
    assert [s.id for s in store.sources_needing_reconcile()] == ["a1", "a2"]


def test_failure_counter_resets_on_success(store):
    store.upsert_sources([spec()], at())
    store.record_outcome("alpha", "failed", "timeout", "none", None, at(1))
    store.record_outcome("alpha", "failed", "http_status", "none", 503, at(2))
    src = store.get_source("alpha")
    assert (src.consecutive_failures, src.last_outcome, src.last_reason, src.last_http_status) == \
        (2, "failed", "http_status", 503)
    assert src.last_success_at is None and src.last_run_at == at(2)
    store.record_outcome("alpha", "unchanged", None, "none", 200, at(3))
    src = store.get_source("alpha")
    assert (src.consecutive_failures, src.last_success_at, src.last_reason) == (0, at(3), None)
    store.record_outcome("alpha", "failed", "timeout", "none", None, at(4))
    store.record_outcome("alpha", "retired", None, "withdrawn", None, at(5))  # neither a success nor a failure
    src = store.get_source("alpha")
    assert (src.consecutive_failures, src.last_success_at, src.last_retrieval) == (1, at(3), "withdrawn")


# ---- documents --------------------------------------------------------------------------------------------------

def test_document_unique_per_source_and_hash(store):
    store.upsert_sources([spec("alpha"), spec("beta", "https://example.org/b")], at())
    first = add_doc(store, "alpha", H1)
    with pytest.raises(DocumentExists):
        add_doc(store, "alpha", H1)
    add_doc(store, "alpha", H2)
    add_doc(store, "beta", H1)
    found = store.find_document("alpha", "https://example.org/a", H1)
    assert found.id == first and found.char_count == len("Texte invente.")
    assert store.find_document("alpha", "https://example.org/a", H3) is None
    with pytest.raises(KeyError):
        add_doc(store, "nope", H1)
    with pytest.raises(DocumentNotFound):
        store.get_document("00000000-0000-0000-0000-000000000000")
    with pytest.raises(DocumentNotFound):
        store.get_document("not-a-uuid")


def test_list_documents_filters_by_state_newest_first(store):
    store.upsert_sources([spec()], at())
    old = add_doc(store, body=H1, fetched_at=at(1))
    new = add_doc(store, body=H2, fetched_at=at(2))
    flagged = add_doc(store, body=H3, state="flagged", findings=[GateFinding(code="x", part="source", count=1)],
                      fetched_at=at(3))
    assert [d.id for d in store.list_documents(None, 10)] == [flagged, new, old]
    assert [d.id for d in store.list_documents("ready", 10)] == [new, old]
    assert [d.id for d in store.list_documents("flagged", 10)] == [flagged]
    assert [d.id for d in store.list_documents(None, 1)] == [flagged]
    assert store.list_documents("rejected", 10) == []
    assert not hasattr(store.list_documents(None, 1)[0], "text")
    counts = store.counts()
    assert counts["ready_documents"] == 2 and counts["flagged_documents"] == 1 and counts["sources"] == 1


# ---- decisions --------------------------------------------------------------------------------------------------

def test_decide_flagged_current_document(store):
    doc = flagged_current(store)
    seen = []

    def before(detail, source):
        seen.append((detail.state, detail.review_round, source.id, store.get_document(doc).state))
        return "audit-77"

    result = store.decide(doc, "confirmed", "user-1", at(5), before)
    assert seen == [("flagged", 1, "alpha", "flagged")]
    assert result.state == "ready" and result.open_findings == ["instruction"]
    [rec] = result.decisions
    assert (rec.review_round, rec.decision, rec.decided_by, rec.decided_at, rec.audit_event_id, rec.findings) == \
        (1, "confirmed", "user-1", at(5), "audit-77", ["instruction"])
    assert result.last_decision == rec and store.get_document(doc).decisions == [rec]
    assert store.get_source("alpha").retrieval_state == "absent"  # nothing held, nothing to withdraw
    assert [d.last_decision for d in store.list_documents("ready", 5)] == [rec]


def test_reject_withdraws_what_retrieval_holds(store):
    held = indexed_source(store)
    store.mark_indexed("alpha", held, "f" * 64, at())
    doc = add_doc(store, body=H2, state="flagged", findings=[GateFinding(code="x", part="visible", count=1)])
    store.set_current("alpha", doc)
    store.mark_absent("alpha")
    store.mark_index_attempt("alpha")  # state present again, as if retrieval held something
    result = store.decide(doc, "rejected", "user-2", at(1), audit_id)
    assert result.state == "rejected"
    assert store.get_source("alpha").retrieval_state == "withdrawal_pending"


def test_decide_conflicts(store):
    called = []

    def before(detail, source):
        called.append(detail.id)
        return "audit-1"

    with pytest.raises(DocumentNotFound):
        store.decide("00000000-0000-0000-0000-000000000000", "confirmed", "u", at(), before)
    with pytest.raises(DocumentNotFound):
        store.decide("not-a-uuid", "confirmed", "u", at(), before)
    # already decided: the round has a decision
    doc = flagged_current(store, "alpha")
    store.decide(doc, "confirmed", "u", at(), before)
    with pytest.raises(DecisionConflict) as err:
        store.decide(doc, "rejected", "u2", at(1), before)
    assert err.value.reason == "already_decided"
    # not flagged: a clean document nobody flagged
    clean = add_doc(store, "alpha", H2)
    with pytest.raises(DecisionConflict) as err:
        store.decide(clean, "confirmed", "u", at(), before)
    assert err.value.reason == "not_flagged"
    # superseded: flagged but no longer the current document
    flagged = add_doc(store, "alpha", H3, "flagged", [GateFinding(code="x", part="visible", count=1)])
    with pytest.raises(DecisionConflict) as err:
        store.decide(flagged, "confirmed", "u", at(), before)
    assert err.value.reason == "superseded"
    # inactive: the source was removed from the configuration
    store.set_current("alpha", flagged)
    store.deactivate_missing([], at(2))
    with pytest.raises(DecisionConflict) as err:
        store.decide(flagged, "confirmed", "u", at(), before)
    assert err.value.reason == "inactive"
    assert called == [doc]  # no conflict ever reached the audit write
    assert store.get_document(flagged).state == "flagged" and store.get_document(flagged).decisions == []


def test_decide_rolls_back_when_commit_fails(store):
    doc = flagged_current(store)
    store._fail_commit = True
    with pytest.raises(RuntimeError):
        store.decide(doc, "confirmed", "reviewer-a", at(1), lambda d, s: "audit-A")
    detail = store.get_document(doc)
    assert detail.state == "flagged" and detail.decisions == [] and detail.last_decision is None
    store._fail_commit = False
    result = store.decide(doc, "confirmed", "reviewer-b", at(2), lambda d, s: "audit-B")
    [rec] = result.decisions
    assert (rec.decided_by, rec.audit_event_id, rec.decided_at) == ("reviewer-b", "audit-B", at(2))


def test_decide_rolls_back_when_audit_callback_raises(store):
    doc = flagged_current(store)

    def boom(detail, source):
        raise LookupError("audit down")

    with pytest.raises(LookupError):
        store.decide(doc, "confirmed", "u", at(), boom)
    detail = store.get_document(doc)
    assert detail.state == "flagged" and detail.decisions == []


def test_reflag_opens_new_review_round(store):
    doc = flagged_current(store)
    store.decide(doc, "confirmed", "u1", at(1), lambda d, s: "audit-1")
    assert store.get_document(doc).review_round == 1
    round_ = store.reflag(doc, ["new_code"])
    assert round_ == 2
    detail = store.get_document(doc)
    assert (detail.state, detail.review_round, detail.open_findings) == ("flagged", 2, ["new_code"])
    assert [d.review_round for d in detail.decisions] == [1]  # the earlier decision stays in the history
    result = store.decide(doc, "confirmed", "u2", at(2), lambda d, s: "audit-2")
    assert [(d.review_round, d.audit_event_id, d.findings) for d in result.decisions] == \
        [(1, "audit-1", ["instruction"]), (2, "audit-2", ["new_code"])]
    assert result.last_decision.review_round == 2 and result.state == "ready"
    with pytest.raises(DecisionConflict) as err:
        store.decide(doc, "rejected", "u3", at(3), audit_id)
    assert err.value.reason == "already_decided"


def test_reflag_of_current_document_withdraws(store):
    doc = indexed_source(store)
    store.reflag(doc, ["x"])
    assert store.get_source("alpha").retrieval_state == "withdrawal_pending"


def test_concurrent_decisions_one_wins(store):
    doc = flagged_current(store)
    outcomes: list[str] = []
    gate = threading.Barrier(2)

    def attempt(who):
        gate.wait()
        try:
            store.decide(doc, "confirmed", who, at(), lambda d, s: f"audit-{who}")
            outcomes.append("ok")
        except DecisionConflict as exc:
            outcomes.append(exc.reason)

    threads = [threading.Thread(target=attempt, args=(w,)) for w in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["already_decided", "ok"]
    assert len(store.get_document(doc).decisions) == 1


# ---- runs and lock ----------------------------------------------------------------------------------------------

def test_run_lock_is_exclusive(store):
    assert store.lock_held() is False
    with store.run_lock() as first:
        assert first is True and store.lock_held() is True
        with store.run_lock() as second:
            assert second is False
        assert store.lock_held() is True  # the refused attempt did not release the holder's lock
    assert store.lock_held() is False
    with store.run_lock() as again:
        assert again is True


def test_run_lock_released_when_block_raises(store):
    with pytest.raises(RuntimeError):
        with store.run_lock() as got:
            assert got
            raise RuntimeError("run crashed")
    assert store.lock_held() is False
    with store.run_lock() as again:
        assert again is True


@sql_only
def test_run_lock_is_exclusive_across_store_instances(store_kind, migrated_url):
    engines = [make_engine(migrated_url), make_engine(migrated_url)]
    try:
        a, b = SqlSourcesStore(engines[0]), SqlSourcesStore(engines[1])
        with a.run_lock() as got_a:
            assert got_a is True
            with b.run_lock() as got_b:
                assert got_b is False and b.lock_held() is False
        with b.run_lock() as got_b:
            assert got_b is True
    finally:
        for e in engines:
            e.dispose()


def test_run_items_kept_in_order(store):
    run = store.start_run("manual", at())
    items = [RunItem(source_id=f"s{i}", outcome="fetched" if i % 2 else None, reason=None, retrieval="none",
                     http_status=200, bytes_read=i, document_id=None, duration_ms=i, error_type=None)
             for i in (3, 1, 2, 0)]
    for item in items:
        store.add_item(run, item)
    later = store.start_run("schedule", at(5), status="skipped", error="run_in_progress")
    store.finish_run(later, "skipped", "run_in_progress", at(5), {})
    store.finish_run(run, "completed", None, at(1), {"fetched": 2, "failed": 0})
    reports = store.list_runs(10)
    assert [r.id for r in reports] == [later, run]
    assert reports[0].items == [] and reports[0].status == "skipped" and reports[0].error == "run_in_progress"
    report = reports[1]
    assert report.items == items  # insertion order, not source id order
    assert (report.trigger, report.status, report.finished_at, report.counts) == \
        ("manual", "completed", at(1), {"fetched": 2, "failed": 0})
    assert [r.id for r in store.list_runs(1)] == [later]


def test_unfinished_run_stays_failed_without_finish_time(store):
    run = store.start_run("manual", at())
    [report] = store.list_runs(5)
    assert (report.id, report.status, report.finished_at) == (run, "failed", None)


# ---- SQL only: transactions -------------------------------------------------------------------------------------

@contextmanager
def fail_nth_source_update(engine, n=2):
    """Fail the n-th UPDATE of the sources table inside one store call: the half-written state shows up when
    a change that must be one transaction is spread over several statements."""
    seen = {"n": 0}

    def hook(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith("UPDATE dalila_sources.sources SET"):
            seen["n"] += 1
            if seen["n"] >= n:
                raise RuntimeError("injected failure")

    sa.event.listen(engine, "before_cursor_execute", hook)
    try:
        yield seen
    finally:
        sa.event.remove(engine, "before_cursor_execute", hook)


@sql_only
def test_set_current_is_one_transaction(store_kind, sql_store):
    ready = indexed_source(sql_store)
    flagged = add_doc(sql_store, body=H2, state="flagged", findings=[GateFinding(code="x", part="source", count=1)])
    before = (ready, "https://example.org/a", "present")
    with fail_nth_source_update(sql_store._engine):
        try:
            sql_store.set_current("alpha", flagged)
        except RuntimeError:
            pass
    src = sql_store.get_source("alpha")
    done = src.current_document_id == flagged and src.retrieval_state == "withdrawal_pending"
    assert done or (src.current_document_id, src.url, src.retrieval_state) == before, f"half-written: {src}"


@sql_only
def test_url_change_is_one_transaction(store_kind, sql_store):
    ready = indexed_source(sql_store)
    before = (ready, "https://example.org/a", "present")
    with fail_nth_source_update(sql_store._engine):
        try:
            sql_store.upsert_sources([spec(url="https://example.org/moved")], at(1))
        except RuntimeError:
            pass
    src = sql_store.get_source("alpha")
    done = src.url == "https://example.org/moved" and src.current_document_id is None \
        and src.retrieval_state == "withdrawal_pending"
    assert done or (src.current_document_id, src.url, src.retrieval_state) == before, f"half-written: {src}"


@sql_only
def test_deactivate_is_one_transaction(store_kind, sql_store):
    indexed_source(sql_store, "alpha")
    indexed_source(sql_store, "beta")
    with fail_nth_source_update(sql_store._engine):
        try:
            sql_store.deactivate_missing([], at(1))
        except RuntimeError:
            pass
    states = {s.id: (s.active, s.retrieval_state) for s in sql_store.list_sources()}
    assert states in ({"alpha": (True, "present"), "beta": (True, "present")},
                      {"alpha": (False, "withdrawal_pending"), "beta": (False, "withdrawal_pending")}), states


@sql_only
def test_upsert_batch_is_one_transaction(store_kind, sql_store):

    good, bad = spec("alpha"), spec("beta", "https://example.org/b")
    seen = {"n": 0}

    def hook(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith("INSERT INTO dalila_sources.sources"):
            seen["n"] += 1
            if seen["n"] == 2:
                raise RuntimeError("injected failure")

    sa.event.listen(sql_store._engine, "before_cursor_execute", hook)
    try:
        with pytest.raises(RuntimeError):
            sql_store.upsert_sources([good, bad], at())
    finally:
        sa.event.remove(sql_store._engine, "before_cursor_execute", hook)
    assert sql_store.list_sources() == []  # the first insert did not survive the second one's failure


@sql_only
def test_decision_and_document_state_are_one_transaction(store_kind, sql_store):
    doc = flagged_current(sql_store)
    with fail_nth_source_update(sql_store._engine, n=1):  # the withdrawal update after the decision rows
        sql_store.decide(doc, "confirmed", "u", at(), audit_id)  # confirmed: no source update, must succeed
    sql_store.reflag(doc, ["y"])
    with fail_nth_source_update(sql_store._engine, n=1):
        with pytest.raises(RuntimeError):
            sql_store.decide(doc, "rejected", "u2", at(1), audit_id)  # rejected current doc updates the source
    detail = sql_store.get_document(doc)
    assert detail.state == "flagged" and [d.review_round for d in detail.decisions] == [1]


# ---- SQL only: engine, schema, migration ------------------------------------------------------------------------

def test_engine_options_and_filter():
    engine = make_engine("postgresql+psycopg://x:y@127.0.0.1:1/n")
    try:
        assert engine.hide_parameters is True and engine.pool._pre_ping is True
        assert engine.logger.name == "sqlalchemy.engine.Engine.dalila_sources"
        record = logging.LogRecord("x", logging.DEBUG, "f", 1, "row (%r)", ("secret",), None)
        assert not engine.logger.filter(record)
        record.levelno = logging.INFO
        assert engine.logger.filter(record)
        engine2 = make_engine("postgresql+psycopg://x:y@127.0.0.1:1/n")
        engine2.dispose()
        assert sum(isinstance(f, sql_adapter._InfoAndAbove) for f in engine.logger.filters) == 1  # added once
    finally:
        engine.dispose()


@sql_only
def test_engine_debug_logs_carry_no_row(store_kind, migrated_url, caplog):
    marker_text, marker_title = "Marqueur Texte Fictif 7Q2X", "Marqueur Titre Fictif 9ZK4"
    marker_url = "https://example.org/marqueur-url-fictive-5LM8"
    for name in ("", "sqlalchemy", "sqlalchemy.engine"):
        caplog.set_level(logging.DEBUG, logger=name)
    engine = make_engine(migrated_url)
    try:
        store = SqlSourcesStore(engine)
        store.upsert_sources([spec("alpha", marker_url, marker_title)], at())
        doc = add_doc(store, text=marker_text, source_text=marker_text, fetched_url=marker_url, final_url=marker_url)
        store.set_current("alpha", doc)
        assert store.get_document(doc).text == marker_text
        store.find_document("alpha", marker_url, H1)
        store.list_documents(None, 5)
        store.list_sources()
        store.record_outcome("alpha", "fetched", None, "none", 200, at())
        records = [r for r in caplog.records if r.name.startswith("sqlalchemy.engine")]
        assert any("dalila_sources" in r.getMessage() for r in records)  # statements are still logged at INFO
        assert not [r for r in records if r.levelno < logging.INFO]
        for record in caplog.records:
            blob = f"{record.getMessage()} {record.args} {record.exc_text}"
            for marker in (marker_text, marker_title, marker_url, H1):
                assert marker not in blob, record.name
        for marker in (marker_text, marker_title, marker_url):
            assert marker not in caplog.text
    finally:
        engine.dispose()


def test_same_bytes_from_another_link_is_another_document(store):
    store.upsert_sources([spec("alpha")], at())
    first = add_doc(store, "alpha", H1, fetched_url="https://example.org/a")
    second = add_doc(store, "alpha", H1, fetched_url="https://example.org/b")
    assert first != second
    assert store.find_document("alpha", "https://example.org/a", H1).id == first
    assert store.find_document("alpha", "https://example.org/b", H1).id == second
    with pytest.raises(DocumentExists):
        add_doc(store, "alpha", H1, fetched_url="https://example.org/b")


def test_long_multibyte_url_is_stored_and_found(store):
    store.upsert_sources([spec("alpha")], at())
    url = "https://example.org/" + "\u00e9\u0645" * 1000
    assert len(url) > 2000
    doc = add_doc(store, "alpha", H1, fetched_url=url, final_url=url)
    assert store.find_document("alpha", url, H1).id == doc
    assert store.find_document("alpha", url + "x", H1) is None


def test_find_document_matches_the_url_itself_not_only_its_hash(store, monkeypatch):
    store.upsert_sources([spec("alpha")], at())
    first = add_doc(store, "alpha", H1, fetched_url="https://example.org/a")
    from modules.dalila_sources import store as store_module
    from modules.dalila_sources.adapters import sql as sql_module
    real = store_module.url_sha256
    forged = lambda url: real("https://example.org/a")  # noqa: E731  every link now hashes like the first
    monkeypatch.setattr(store_module, "url_sha256", forged)
    monkeypatch.setattr(sql_module, "url_sha256", forged)
    assert store.find_document("alpha", "https://example.org/a", H1).id == first
    assert store.find_document("alpha", "https://example.org/other", H1) is None


@sql_only
def test_error_text_carries_no_stored_value(store_kind, sql_store):
    marker = "Marqueur Erreur Fictif 3WQ6"
    with pytest.raises(Exception) as err:
        sql_store.insert_document(source_id="alpha", fetched_url=marker, body_sha256=marker, content_sha256=H3,
                                  text=marker, source_text=None, fetched_at=at(), final_url=marker,
                                  gate_version="1", findings=[], state="ready", open_findings=[])
    assert marker not in str(err.value) and marker not in repr(err.value)


@sql_only
def test_tables_match_the_models(store_kind, migrated_url):
    engine = make_engine(migrated_url)
    try:
        with engine.connect() as conn:
            for table in sql_adapter.metadata.sorted_tables:
                columns = {r[0]: (r[1], r[2]) for r in conn.execute(sa.text(
                    "SELECT column_name, is_nullable, data_type FROM information_schema.columns "
                    "WHERE table_schema = 'dalila_sources' AND table_name = :t"), {"t": table.name})}
                assert set(columns) == {c.name for c in table.columns}, table.name
                for column in table.columns:
                    assert (columns[column.name][0] == "YES") == column.nullable, (table.name, column.name)
    finally:
        engine.dispose()


@sql_only
def test_database_refuses_bad_values(store_kind, sql_store):
    sql_store.upsert_sources([spec()], at())
    with sql_store._engine.connect() as conn:
        for statement in (
            "UPDATE dalila_sources.sources SET retrieval_state = 'maybe'",
            "UPDATE dalila_sources.sources SET kind = 'doc'",
        ):
            with pytest.raises(sa.exc.IntegrityError):
                conn.execute(sa.text(statement))
            conn.rollback()
    doc = flagged_current(sql_store, "beta")
    sql_store.decide(doc, "confirmed", "u", at(), audit_id)
    with sql_store._engine.connect() as conn:
        with pytest.raises(sa.exc.IntegrityError):  # one decision per document and round, enforced by the database
            conn.execute(sa.text(
                "INSERT INTO dalila_sources.decisions (id, document_id, review_round, decision, findings, decided_by,"
                " decided_at, audit_event_id) VALUES (gen_random_uuid(), :d, 1, 'rejected', '[]', 'x', now(), 'a')"),
                {"d": doc})


@sql_only
def test_downgrade_removes_exactly_what_upgrade_created(store_kind):
    owner = next(o for o in owners() if o.name == "dalila_sources")

    def relations(conn) -> set[str]:
        return {r[0] for r in conn.execute(sa.text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'dalila_sources'"))}

    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            with engine.connect() as conn:
                full = relations(conn)
            assert {"sources", "documents", "decisions", "runs", "run_items"} <= full
            with engine.begin() as conn:
                command.downgrade(migrations._config(owner, conn), "dalila_sources_0001")
            with engine.connect() as conn:
                after = relations(conn)
                assert after == {"alembic_version", "alembic_version_pkc"}, after
                assert migrations.current(engine=engine)["dalila_sources"] == "dalila_sources_0001"
            with engine.begin() as conn:
                command.upgrade(migrations._config(owner, conn), "head")
            with engine.connect() as conn:
                assert relations(conn) == full
        finally:
            engine.dispose()
