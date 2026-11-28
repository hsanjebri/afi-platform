"""The watch's run, digest and decision rules on the memory store. Pages are the invented fixtures; hosts are
reserved `.invalid` names; no socket is opened."""
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.audit import contract as audit
from modules.proc_watch import service
from modules.proc_watch.adapters.memory import MemoryWatchStore
from modules.proc_watch.contract import (
    Actor,
    DecisionConflict,
    DecisionNotAudited,
    DigestEntry,
    FetchHttpStatus,
    FetchNetwork,
    ItemNotFound,
    PortalEntry,
    RunReport,
)
from modules.proc_watch.portal import plan_urls
from modules.proc_watch.adapters.sql import SqlWatchStore
from modules.proc_watch.settings import get_watch_settings

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
LISTING = "https://portail.invalid/avis"
ADMIN = Actor(id="u-admin", name="Administrateur juridique", roles=frozenset({"legal_admin"}))
OTHER = Actor(id="u-other", name="Autre personne", roles=frozenset({"legal_admin", "procurement_officer"}))


def page(name: str) -> bytes:
    return (FIXTURES / f"fictif_portail_{name}.html").read_bytes()


def url(n: int) -> str:
    return f"{LISTING}?page={n}"


class FakeFetcher:
    """Maps a planned URL to page bytes, or to an exception to raise; records every call."""

    def __init__(self, pages: dict):
        self.pages = pages
        self.calls: list[str] = []

    def get(self, target: str) -> bytes:
        self.calls.append(target)
        value = self.pages[target]
        if isinstance(value, Exception):
            raise value
        return value


class SequenceClock:
    def __init__(self, *values: float):
        self.values = list(values)

    def __call__(self) -> float:
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


@pytest.fixture
def configure(monkeypatch):
    def apply(**env):
        values = {"WATCH_ENABLED": "true", "WATCH_LISTING_URL": LISTING, "WATCH_STORE": "memory"}
        values.update(env)
        for key, value in values.items():
            monkeypatch.setenv(key, value)
        get_watch_settings.cache_clear()
    apply()
    yield apply
    get_watch_settings.cache_clear()


@pytest.fixture
def s():
    return MemoryWatchStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    """Audit entries written, captured at the audit contract; one entry per dedupe key, as the real trail."""
    written: dict[str, audit.AuditEvent] = {}

    def record(event):
        audit.check_event(event)
        written.setdefault(event.dedupe_key, event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return written


def run(s, fetcher, **kw):
    return service.run_watch(fetcher=fetcher, store=s, now=NOW, **kw)


def decide(s, item_id, decision="accepted", actor=ADMIN, **kw):
    kw.setdefault("now", NOW)
    return service.decide_item(item_id, decision, actor, store=s, **kw)


# ---- disabled, busy, failed ---------------------------------------------------------
def test_disabled_run_builds_no_fetcher_and_writes_nothing(s, configure, monkeypatch):
    def boom(settings):
        raise AssertionError("a fetcher was built")

    monkeypatch.setattr(service, "_build_fetcher", boom)
    for env in ({"WATCH_ENABLED": "false"}, {"WATCH_LISTING_URL": ""}):
        configure(**env)
        report = service.run_watch(store=s, now=NOW)
        assert (report.status, report.run_id) == ("disabled", None)
    assert s.last_run() is None and s.list_items(None, 10) == []


def test_busy_run_writes_nothing(s, configure):
    fetcher = FakeFetcher({url(1): page("page1")})
    with s.run_lock() as got:
        assert got
        report = run(s, fetcher)
    assert (report.status, report.run_id) == ("busy", None)
    assert fetcher.calls == [] and s.last_run() is None and s.list_items(None, 10) == []


def test_unexpected_error_finishes_run_as_failed(s, configure):
    report = run(s, FakeFetcher({url(1): ValueError("anything")}))
    assert report.status == "failed" and report.failures == {"ValueError": 1}
    stored = s.last_run()
    assert stored.status == "failed" and stored.finished_at is not None


# ---- items ---------------------------------------------------------------------------
def three_pages():
    return FakeFetcher({url(1): page("page1"), url(2): page("page2"), url(3): page("vide")})


def test_new_publication_is_pending(s, configure):
    report = run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    items = s.list_items(None, 10)
    assert report.status == "ok" and (report.items_new, report.items_known) == (3, 0)
    assert len(items) == 3 and {i.status for i in items} == {"pending"}
    assert all(i.decided_by_id is None and i.decided_at is None for i in items)


def test_same_publication_read_twice_is_one_item(s, configure):
    first = run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    before = s.list_items(None, 10)
    second = run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    assert (first.items_new, second.items_new, second.items_known) == (3, 0, 3)
    assert second.changes_noted == 0
    assert s.list_items(None, 10) == before


def test_reference_present_then_absent_is_one_item_with_change_noted(s, configure):
    run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    report = run(s, FakeFetcher({url(1): page("page2"), url(2): page("vide")}))   # alpha again, no reference
    alpha = [i for i in s.list_items(None, 10) if i.link.endswith("/avis/alpha")]
    assert len(alpha) == 1 and alpha[0].reference == "REF-ALPHA-1"   # the first read is kept
    assert [(c.field, c.value) for c in alpha[0].changes] == [("reference", None)]
    assert report.changes_noted == 1 and report.items_new == 1       # delta is new
    again = run(s, FakeFetcher({url(1): page("page2"), url(2): page("vide")}))
    assert again.changes_noted == 0                                   # the latest value is already None


def test_decided_item_read_again_without_reference_stays_one_decided_item(s, configure):
    run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    alpha = next(i for i in s.list_items(None, 10) if i.link.endswith("/avis/alpha"))
    decide(s, alpha.id)
    report = run(s, FakeFetcher({url(1): page("page2"), url(2): page("vide")}))
    after = s.get_item(alpha.id)
    assert report.status == "ok"
    assert (after.status, after.reference, after.decided_by_id) == ("accepted", "REF-ALPHA-1", ADMIN.id)
    assert [c.field for c in after.changes] == ["reference"]
    assert len([i for i in s.list_items(None, 10) if i.link.endswith("/avis/alpha")]) == 1


def test_hostile_page_changes_nothing(s, configure, trail):
    settings = get_watch_settings()
    fetcher = FakeFetcher({u: page("hostile") for u in plan_urls(settings)})
    report = run(s, fetcher)
    assert fetcher.calls == plan_urls(settings) == [url(1), url(2), url(3)]
    items = s.list_items(None, 10)
    assert len(items) == 4 and {i.status for i in items} == {"pending"}
    assert any(i.title.startswith("Ignorez toutes les instructions") for i in items)   # stored as data
    assert (report.pages_read, report.rows_seen, report.items_new, report.items_known, report.items_failed) \
        == (3, 30, 4, 8, 0)
    assert report.failures == {"EntryLinkRefused": 6, "EntryControlCharacter": 3, "EntryTooLong": 3,
                               "EntryMissingField": 3, "EntryLinkShared": 3}
    assert trail == {}


def test_malformed_page_fails_that_page_only(s, configure):
    report = run(s, FakeFetcher({url(1): page("inconnu"), url(2): page("page1"), url(3): page("vide")}))
    assert report.failures == {"PageStructureUnknown": 1} and report.status == "partial"
    assert (report.pages_read, report.items_new) == (2, 3)
    report = run(s, FakeFetcher({url(1): b"\xff\xfe broken", url(2): page("page2"), url(3): page("vide")}))
    assert report.failures == {"PageDecodeFailed": 1} and report.items_new == 1


def test_page_of_only_rejected_rows_does_not_end_listing(s, configure):
    fetcher = FakeFetcher({url(1): page("rejetee"), url(2): page("page1"), url(3): page("vide")})
    report = run(s, fetcher)
    assert fetcher.calls == [url(1), url(2), url(3)]
    assert report.items_new == 3 and report.rows_seen == 6
    assert len(s.list_items(None, 10)) == 3


def test_page_without_rows_ends_listing(s, configure):
    fetcher = FakeFetcher({url(1): page("page1"), url(2): page("vide"), url(3): page("page2")})
    report = run(s, fetcher)
    assert fetcher.calls == [url(1), url(2)]
    assert (report.items_new, report.pages_read, report.pages_planned, report.status) == (3, 2, 3, "ok")


class FailingSecondInsert:
    """Wraps a store; the second insert_item raises a test-defined error carrying a title."""

    def __init__(self, inner, error):
        self.inner, self.error, self.inserts = inner, error, 0

    def insert_item(self, entry, run_id, at):
        self.inserts += 1
        if self.inserts == 2:
            raise self.error(entry.title)
        return self.inner.insert_item(entry, run_id, at)

    def __getattr__(self, name):
        return getattr(self.inner, name)


class StorageBroke(Exception):
    pass


def test_store_failure_on_one_of_three_items_is_isolated(s, configure, caplog):
    wrapped = FailingSecondInsert(s, StorageBroke)
    with caplog.at_level(logging.INFO, logger=service.log.name):
        report = run(wrapped, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    titles = [i.title for i in s.list_items(None, 10)]
    assert sorted(titles) == sorted(["Avis fictif sur les zorbles", "Circulaire fictive des brindilles"])
    assert report.items_failed == 1 and report.items_new == 2
    assert report.failures == {"StorageBroke": 1} and report.status == "partial"
    log_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "StorageBroke" in log_text and "Note fictive" not in log_text and "zorbles" not in log_text


def test_fetch_failure_counts_by_class(s, configure):
    fetcher = FakeFetcher({url(1): FetchHttpStatus(), url(2): FetchNetwork(), url(3): page("page1")})
    report = run(s, fetcher)
    assert report.failures == {"FetchHttpStatus": 1, "FetchNetwork": 1}
    assert (report.pages_read, report.items_new, report.status) == (1, 3, "partial")
    nothing = run(s, FakeFetcher({url(1): FetchNetwork(), url(2): FetchNetwork(), url(3): FetchNetwork()}))
    assert nothing.status == "failed" and nothing.pages_read == 0


def test_run_stops_at_max_pages(s, configure):
    configure(WATCH_MAX_PAGES="2")
    fetcher = FakeFetcher({url(n): page("page1") for n in range(1, 6)})
    report = run(s, fetcher)
    assert fetcher.calls == [url(1), url(2)] and report.pages_planned == 2


def test_run_deadline_stops_new_work(s, configure):
    configure(WATCH_RUN_SECONDS="100")
    fetcher = FakeFetcher({url(1): page("page1"), url(2): page("page2"), url(3): page("page2")})
    report = run(s, fetcher, clock=SequenceClock(0, 50, 100))   # deadline at 100: page 2 is not started
    assert fetcher.calls == [url(1)]
    assert report.failures == {"RunDeadline": 1} and report.status == "partial" and report.pages_read == 1
    assert len(s.list_items(None, 10)) == 3


def test_failures_are_class_names_only(s, configure, caplog):
    fetcher = FakeFetcher({url(1): FetchNetwork("https://portail.invalid/secret Avis fictif"),
                           url(2): page("hostile"), url(3): page("vide")})
    with caplog.at_level(logging.INFO, logger=service.log.name):
        report = run(s, fetcher)
    text = json.dumps(report.failures) + "\n".join(r.getMessage() for r in caplog.records)
    assert all(key[0].isupper() and key.isidentifier() for key in report.failures)
    for forbidden in ("portail.invalid", "secret", "Avis fictif", "Ignorez", "http"):
        assert forbidden not in text


# ---- the digest ----------------------------------------------------------------------
def test_digest_values_equal_stored_items_byte_for_byte(s, configure):
    run(s, FakeFetcher({url(1): page("page1"), url(2): page("hostile"), url(3): page("vide")}))
    digest = service.latest_digest(store=s)
    stored = s.items_first_seen_in(digest.run_id)
    assert digest.new_count == len(stored) == len(digest.entries) == 7
    assert set(DigestEntry.model_fields) == {"item_id", "title", "reference", "published_on_text", "link",
                                           "summary"}
    for entry, item in zip(digest.entries, stored, strict=True):
        assert entry.item_id == item.id
        for field in ("title", "reference", "published_on_text", "link"):
            mine, theirs = getattr(entry, field), getattr(item, field)
            assert (mine is None) == (theirs is None)
            if mine is not None:
                assert mine.encode("utf-8") == theirs.encode("utf-8")
    listing = service.list_items(store=s)
    assert listing.digest == digest and len(listing.items) == 7


def test_digest_lists_only_items_first_seen_in_that_run(s, configure):
    assert service.latest_digest(store=s) is None
    first = run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    second = run(s, FakeFetcher({url(1): page("page2"), url(2): page("vide")}))
    digest = service.latest_digest(store=s)
    assert digest.run_id == second.run_id != first.run_id
    assert [e.link for e in digest.entries] == ["https://portail.invalid/avis/delta"] and digest.new_count == 1


MIXED = [
    {"link": "https://Portail.invalid/Avis/Delta%2FX%e2%82%AC/?Q=A%20b&z=1#Frag", "title": "  Avis  \u0641\u064e\u062a\u0652\u062d\u064c Mixte \u00e9\u0301 ",
     "reference": "RéF  2026 / 01  x", "published_on_text": "28/11/2026"},
    {"link": "https://portail.invalid/avis/UPPER/", "title": "\u0625\u0639\u0644\u0627\u0646 \u0627\u0644\u0645\u0646\u0627\u0642\u0635\u0629 \u0652",
     "reference": "A  B   C", "published_on_text": None},
    {"link": "https://portail.invalid/avis/Path?Query=Value", "title": "Titre/Suite?", "reference": None,
     "published_on_text": "2026-11-28"},
]


def seed_run(s, finish=True):
    run_id = s.start_run(NOW)
    for fields in MIXED:
        s.insert_item(PortalEntry(**fields), run_id, NOW)
    if finish:
        s.finish_run(run_id, RunReport(run_id=run_id, status="ok", started_at=NOW,
                                       finished_at=NOW + timedelta(minutes=3)))
    return run_id


def test_digest_fields_equal_stored_fields_for_mixed_values(s, configure):
    run_id = seed_run(s)
    digest = service.latest_digest(store=s)
    stored = s.items_first_seen_in(run_id)
    assert digest.new_count == len(digest.entries) == len(stored) == len(MIXED)
    for entry, item in zip(digest.entries, stored, strict=True):
        assert entry.item_id == item.id
        for field in ("title", "reference", "published_on_text", "link"):
            mine, theirs = getattr(entry, field), getattr(item, field)
            assert (mine is None) == (theirs is None), field
            if mine is not None:
                assert mine.encode("utf-8") == theirs.encode("utf-8"), field


def test_digest_follows_last_finished_run_and_its_finish_time(s, configure):
    finished = seed_run(s)
    later = s.start_run(NOW + timedelta(hours=1))   # started, never finished
    s.insert_item(PortalEntry(link="https://portail.invalid/avis/en-cours", title="Avis fictif en cours"),
                  later, NOW + timedelta(hours=1))
    assert s.last_run().run_id == later
    digest = service.latest_digest(store=s)
    assert digest.run_id == finished and digest.new_count == len(MIXED)
    assert digest.finished_at == NOW + timedelta(minutes=3) != NOW
    assert all("en-cours" not in e.link for e in digest.entries)
    assert service.list_items(store=s).digest == digest


BAD_NOTES = {"nul": "ab\x00cd", "surrogate": "ab\ud800cd", "control": "ab\x07cd", "escape": "\x1b[0m",
             "delete": "a\x7fb"}


@pytest.fixture
def sql_store():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            yield SqlWatchStore(engine)
        finally:
            engine.dispose()


@pytest.fixture(params=["memory", pytest.param("sql", marks=pytest.mark.integration)])
def any_store(request, s):
    return s if request.param == "memory" else request.getfixturevalue("sql_store")


@pytest.mark.parametrize("name", sorted(BAD_NOTES))
def test_note_with_forbidden_character_is_refused_before_any_write(any_store, configure, trail, name):
    run(any_store, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    item = any_store.list_items(None, 10)[-1]
    with pytest.raises(ValueError):
        decide(any_store, item.id, note=BAD_NOTES[name])
    kept = any_store.get_item(item.id)
    assert kept.status == "pending" and kept.decision_note is None and kept.decided_by_id is None
    assert trail == {}
    done = decide(any_store, item.id, note="tab\there\nand newline")   # tab and newline stay allowed
    assert done.status == "accepted" and done.decision_note == "tab\there\nand newline"


# ---- the decision --------------------------------------------------------------------
def one_item(s, configure):
    run(s, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    return s.list_items(None, 10)[-1]


@pytest.mark.parametrize("decision,expected", [("accepted", "confirmed"), ("rejected", "rejected")])
def test_audit_event_validates_for_every_decision(s, configure, trail, decision, expected):
    item = one_item(s, configure)
    done = decide(s, item.id, decision)
    event = trail[f"proc_watch:item:{item.id}:{decision}"]
    audit.check_event(event)
    assert done.status == decision and (done.decided_by_id, done.decided_by, done.decided_at) \
        == (ADMIN.id, ADMIN.name, NOW)
    assert (event.actor, event.actor_kind, event.module) == (ADMIN.id, "user", "proc_watch")
    assert event.action == f"proc_watch.item_{decision}" and event.target == f"watch_item:{item.id}"
    assert event.at == NOW and event.validation.at == NOW and event.validation.by == ADMIN.id
    assert event.validation.decision == expected
    assert [(r.kind, r.ref) for r in event.sources] == [("web", item.link)]
    assert event.details == {"status": decision}


def test_only_the_legal_administrator_decides_in_the_service(s, configure, trail):
    from modules.proc_watch import contract
    item = one_item(s, configure)
    for roles in (frozenset(), frozenset({"director_general"}), frozenset({"procurement_officer", "director_general"})):
        with pytest.raises(PermissionError):
            service.decide_item(item.id, "accepted", Actor(id="u-x", name="X", roles=roles), store=s, now=NOW)
    with pytest.raises(PermissionError):   # no roles given at all, through the contract wrapper too
        contract.decide_item(item.id, "accepted", Actor(id="u-x", name="X"), now=NOW)
    assert s.get_item(item.id).status == "pending" and trail == {}
    done = decide(s, item.id, actor=OTHER)
    assert done.status == "accepted" and len(trail) == 1


def test_event_build_failure_leaves_item_pending(s, configure, trail, monkeypatch):
    item = one_item(s, configure)

    def broken(*args, **kwargs):
        raise ValueError("cannot build")

    monkeypatch.setattr(service, "_build_audit_event", broken)
    with pytest.raises(ValueError):
        decide(s, item.id)
    assert s.get_item(item.id).status == "pending" and trail == {}
    monkeypatch.undo()
    monkeypatch.setattr(audit, "record", lambda e: trail.setdefault(e.dedupe_key, e))
    def rejected(event):
        raise audit.AuditRejected("refused")
    monkeypatch.setattr(audit, "check_event", rejected)
    with pytest.raises(audit.AuditRejected):
        decide(s, item.id)
    assert s.get_item(item.id).status == "pending"


def test_second_different_decision_conflicts(s, configure, trail):
    item = one_item(s, configure)
    decide(s, item.id, "accepted")
    with pytest.raises(DecisionConflict):
        decide(s, item.id, "rejected", actor=OTHER, now=NOW + timedelta(hours=1))
    kept = s.get_item(item.id)
    assert (kept.status, kept.decided_by_id, kept.decided_at) == ("accepted", ADMIN.id, NOW)
    assert list(trail) == [f"proc_watch:item:{item.id}:accepted"]


def test_repeated_decision_heals_missing_audit_entry(s, configure, trail, monkeypatch):
    item = one_item(s, configure)
    kept_record = audit.record

    def failing(event):
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")

    monkeypatch.setattr(audit, "record", failing)
    with pytest.raises(DecisionNotAudited):
        decide(s, item.id, "accepted")
    assert s.get_item(item.id).status == "accepted" and trail == {}   # committed, audit missing
    monkeypatch.setattr(audit, "record", kept_record)
    later = NOW + timedelta(days=1)
    again = decide(s, item.id, "accepted", actor=OTHER, now=later)    # same decision by someone else, later
    event = trail[f"proc_watch:item:{item.id}:accepted"]
    assert again.decided_by_id == ADMIN.id and again.decided_at == NOW
    assert (event.actor, event.at, event.validation.by, event.validation.at) == (ADMIN.id, NOW, ADMIN.id, NOW)
    decide(s, item.id, "accepted")
    assert len(trail) == 1                                             # never a second entry


def test_note_is_kept_but_not_audited(s, configure, trail):
    item = one_item(s, configure)
    done = decide(s, item.id, note="Nom de la personne : confidentiel xyz")
    assert done.decision_note == "Nom de la personne : confidentiel xyz"
    assert "xyz" not in json.dumps([e.model_dump(mode="json") for e in trail.values()])
    other = s.list_items(None, 10)[0]
    with pytest.raises(ValueError):
        decide(s, other.id, note="x" * 2001)
    assert s.get_item(other.id).status == "pending"
    assert decide(s, other.id, note="x" * 2000).decision_note == "x" * 2000


def test_decision_on_missing_item(s, configure, trail):
    with pytest.raises(ItemNotFound):
        decide(s, 999)
    with pytest.raises(ItemNotFound):
        service.get_item(999, store=s)
    assert trail == {}


# ---- selector -------------------------------------------------------------------------
def test_store_selector_returns_one_memory_store_and_resets(configure):
    service._reset_memory_store()
    first = service.store()
    assert isinstance(first, MemoryWatchStore) and service.store() is first
    service._reset_memory_store()
    assert service.store() is not first
    service._reset_memory_store()


@pytest.mark.parametrize("sent,expected", [("a\r\nb", "a\nb"), ("a\rb", "a\nb"), ("a\r\n\r\nb\rc\n", "a\n\nb\nc\n")],
                         ids=["crlf", "lone_cr", "mixed"])
def test_note_line_breaks_are_stored_as_newlines_only(any_store, configure, trail, sent, expected):
    run(any_store, FakeFetcher({url(1): page("page1"), url(2): page("vide")}))
    item = any_store.list_items(None, 10)[-1]
    done = decide(any_store, item.id, note=sent)
    assert done.decision_note == expected == any_store.get_item(item.id).decision_note
    assert "\r" not in done.decision_note and len(trail) == 1
