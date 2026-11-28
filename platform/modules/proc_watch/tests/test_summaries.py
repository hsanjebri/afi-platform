"""The optional model-written summary of a new item, on the memory store with a fake summariser. No model, no
socket, no inference or guards import: the summariser is injected. Hosts are reserved `.invalid` names."""
import logging
import threading
import time
from datetime import UTC, datetime

import pytest

from modules.audit import contract as audit
from modules.proc_watch import service
from modules.proc_watch.adapters.memory import MemoryWatchStore
from modules.proc_watch.contract import (
    SUMMARY_LABEL_AR,
    SUMMARY_LABEL_FR,
    Actor,
    FetchNetwork,
)
from modules.proc_watch.settings import get_watch_settings

from .test_service import FakeFetcher, SequenceClock, page, url

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
ADMIN = Actor(id="u-admin", name="Administrateur juridique", roles=frozenset({"legal_admin"}))
GOOD = "Avis fictif relatif aux zorbles et aux quimbles."


@pytest.fixture
def s():
    return MemoryWatchStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    written: dict = {}

    def record(event):
        audit.check_event(event)
        written.setdefault(event.dedupe_key, event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return written


@pytest.fixture
def configure(monkeypatch):
    def apply(**env):
        values = {"WATCH_ENABLED": "true", "WATCH_LISTING_URL": "https://portail.invalid/avis",
                  "WATCH_STORE": "memory", "WATCH_MAX_SUMMARIES": "20"}
        values.update(env)
        for key, value in values.items():
            monkeypatch.setenv(key, value)
        get_watch_settings.cache_clear()
    apply()
    yield apply
    get_watch_settings.cache_clear()


class Scripted:
    """A fake summariser: returns the scripted replies in order (an exception is raised); records its calls."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[tuple[str, float]] = []

    def __call__(self, source_text: str, deadline_s: float) -> str:
        self.calls.append((source_text, deadline_s))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def fetcher():
    return FakeFetcher({url(1): page("page1"), url(2): page("vide")})


def run(s, summariser, f=None, **kw):
    return service.run_watch(fetcher=f or fetcher(), store=s, now=NOW, summariser=summariser, **kw)


def counters(report):
    return (report.summaries_kept, report.summaries_refused, report.summaries_unavailable,
            report.summaries_skipped)


def verbatim(item):
    return (item.title, item.reference, item.published_on_text, item.excerpt, item.link)


# ---- kept summaries ------------------------------------------------------------------
def test_kept_summary_is_the_checked_text_with_labels(s, configure):
    report = run(s, Scripted("  " + GOOD + "\n"))
    assert counters(report) == (3, 0, 0, 0) and report.status == "ok"
    for item in s.list_items(None, 10):
        assert item.summary.text == GOOD  # stripped, character for character
        assert item.summary.generated is True and item.summary.review == "à valider"
        assert (item.summary.label_fr, item.summary.label_ar) == (SUMMARY_LABEL_FR, SUMMARY_LABEL_AR)
    assert all(e.summary.text == GOOD for e in service.latest_digest(store=s).entries)


@pytest.mark.parametrize("reply", [
    "Le délai est d'un jour.", "Le délai est بثلاثين يوما.", "Publié en févr. dernier.", "Publié بأكتوبر.",
])
def test_audit_cases_are_refused_through_the_watch(s, configure, reply):
    report = run(s, Scripted(reply))
    assert counters(report) == (0, 3, 0, 0)
    assert all(i.summary is None for i in s.list_items(None, 10))


@pytest.mark.parametrize("reply", ["   \n", "mot " * 150 + "x"])
def test_overlong_or_blank_reply_is_refused(s, configure, reply):
    report = run(s, Scripted(reply))
    assert counters(report) == (0, 3, 0, 0)
    assert all(i.summary is None for i in s.list_items(None, 10))


# ---- verbatim, status, decision ------------------------------------------------------
@pytest.mark.parametrize("replies,expected", [
    ((GOOD,), (3, 0, 0, 0)), (("Délai de 30 jours.",), (0, 3, 0, 0)),
    ((RuntimeError("boom"),), (0, 0, 3, 0)), ((GOOD,), None)])
def test_verbatim_fields_identical_whatever_the_summary(s, configure, replies, expected):
    base = MemoryWatchStore()
    configure(WATCH_MAX_SUMMARIES="0")
    run(base, Scripted(GOOD))
    configure(WATCH_MAX_SUMMARIES="20" if expected else "0")
    report = run(s, Scripted(*replies))
    if expected:
        assert counters(report) == expected
    else:
        assert counters(report) == (0, 0, 0, 3)
    assert [verbatim(i) for i in s.list_items(None, 10)] == [verbatim(i) for i in base.list_items(None, 10)]
    mine, theirs = service.latest_digest(store=s).entries, service.latest_digest(store=base).entries
    for a, b in zip(mine, theirs, strict=True):
        assert (a.title, a.reference, a.published_on_text, a.link) == \
               (b.title, b.reference, b.published_on_text, b.link)


def test_summary_changes_no_status_and_writes_no_audit(s, configure, trail):
    run(s, Scripted(GOOD))
    assert {i.status for i in s.list_items(None, 10)} == {"pending"}
    assert all(i.decided_by_id is None and i.decided_at is None for i in s.list_items(None, 10))
    assert trail == {}


def test_decision_keeps_the_summary(s, configure):
    run(s, Scripted(GOOD))
    item = s.list_items(None, 10)[0]
    decided = service.decide_item(item.id, "accepted", ADMIN, store=s, now=NOW)
    assert decided.status == "accepted" and decided.summary == item.summary
    assert s.get_item(item.id).summary == item.summary


# ---- no model, no error --------------------------------------------------------------
def test_unavailable_model_gives_no_summary_and_ok_status(s, configure):
    report = run(s, Scripted(RuntimeError("no model")))
    assert counters(report) == (0, 0, 3, 0) and report.status == "ok" and report.failures == {}
    assert all(i.summary is None for i in s.list_items(None, 10))


def test_slow_model_counts_unavailable(s, configure):
    configure(WATCH_SUMMARY_SECONDS="1")
    release = threading.Event()

    def slow(text, deadline_s):
        release.wait(30)
        return GOOD

    try:
        started = time.monotonic()
        report = run(s, slow)
        assert time.monotonic() - started < 10
    finally:
        release.set()
    assert counters(report) == (0, 0, 1, 2) and report.status == "ok"


def test_no_model_call_starts_after_the_phase_returns(s, configure):
    configure(WATCH_SUMMARY_SECONDS="1")
    release, left = threading.Event(), threading.Event()
    starts: list[float] = []

    def slow(text, deadline_s):
        starts.append(deadline_s)
        try:
            release.wait(30)
        finally:
            left.set()
        return GOOD

    try:
        report = run(s, slow)
    finally:
        release.set()
    assert left.wait(10)
    time.sleep(0.3)
    assert len(starts) == 1 and counters(report) == (0, 0, 1, 2)


# ---- time bound ----------------------------------------------------------------------
class MovableClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


def test_summaries_stop_at_the_run_deadline(s, configure):
    configure(WATCH_RUN_SECONDS="100")
    clock = MovableClock()
    calls = []

    def passes_the_deadline(text, deadline_s):
        calls.append(deadline_s)
        clock.value = 100.0
        return GOOD

    report = run(s, passes_the_deadline, clock=clock)
    assert len(calls) == 1 and counters(report) == (1, 0, 0, 2) and report.status == "ok"


def test_nothing_submitted_when_the_deadline_is_reached_at_the_check(s, configure):
    configure(WATCH_RUN_SECONDS="100")
    summariser = Scripted(GOOD)
    # reads: the deadline, two page checks, then exactly the deadline at the single read of the first item
    report = run(s, summariser, clock=SequenceClock(0, 0, 0, 100))
    assert summariser.calls == [] and counters(report) == (0, 0, 0, 3)


@pytest.mark.parametrize("run_seconds,expected", [("100", 20.0), ("5", 5.0)])
def test_summariser_receives_the_phase_timeout(s, configure, run_seconds, expected):
    configure(WATCH_RUN_SECONDS=run_seconds, WATCH_SUMMARY_SECONDS="20")
    summariser = Scripted(GOOD)
    run(s, summariser, clock=lambda: 0.0)
    assert summariser.calls and all(d == expected and d > 0 for _, d in summariser.calls)


class CountingClock:
    """Constant clock that counts its reads."""

    def __init__(self):
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return 0.0


def test_remaining_time_is_read_once_per_item(s, configure):
    configure(WATCH_RUN_SECONDS="100")
    summariser = Scripted(GOOD)
    reads_at_call: list[int] = []
    clock = CountingClock()

    def watching(text, deadline_s):
        reads_at_call.append(clock.reads)
        return summariser(text, deadline_s)

    report = run(s, watching, clock=clock)
    assert counters(report) == (3, 0, 0, 0) and len(reads_at_call) == 3
    # one read per item (the same value checks and bounds the wait): the reads grow by exactly one between calls
    assert [b - a for a, b in zip(reads_at_call, reads_at_call[1:])] == [1, 1]


def test_summaries_run_after_all_pages(s, configure):
    configure(WATCH_MAX_PAGES="2")
    f = FakeFetcher({url(1): page("page1"), url(2): page("page2")})
    seen = []

    def watching(text, deadline_s):
        seen.append(len(f.calls))
        return GOOD

    report = run(s, watching, f=f)
    assert report.pages_planned == 2 and seen and set(seen) == {2}


# ---- counters ------------------------------------------------------------------------
def test_counters_account_for_every_new_item(s, configure):
    configure(WATCH_MAX_SUMMARIES="2")
    report = run(s, Scripted(GOOD, RuntimeError("down")))
    assert counters(report) == (1, 0, 1, 1)
    assert sum(counters(report)) == report.items_new == 3
    stored = s.last_run()
    assert counters(stored) == counters(report)


def test_counters_account_for_every_new_item_after_a_crash(s, configure):
    f = FakeFetcher({url(1): page("page1"), url(2): RuntimeError("anything")})
    summariser = Scripted(GOOD)
    report = run(s, summariser, f=f)
    assert report.status == "failed" and report.items_new == 3 and len(summariser.calls) == 3
    assert sum(counters(report)) == report.items_new and counters(report) == (3, 0, 0, 0)


def test_counters_when_the_store_refuses_the_summary(s, configure, monkeypatch):
    def refuse(item_id, text, at):
        raise RuntimeError("store down")

    monkeypatch.setattr(s, "insert_summary", refuse)
    report = run(s, Scripted(GOOD))
    assert counters(report) == (0, 0, 3, 0) and report.status == "ok"


def test_known_item_is_not_summarised_again(s, configure):
    first = run(s, Scripted(GOOD))
    summariser = Scripted(GOOD)
    second = run(s, summariser)
    assert counters(first) == (3, 0, 0, 0)
    assert summariser.calls == [] and second.items_new == 0 and counters(second) == (0, 0, 0, 0)


def test_max_summaries_zero_attempts_nothing(s, configure):
    configure(WATCH_MAX_SUMMARIES="0")
    summariser = Scripted(GOOD)
    report = run(s, summariser)
    assert summariser.calls == [] and counters(report) == (0, 0, 0, 3)


def test_source_text_reaches_the_summariser_as_the_non_empty_fields(s, configure):
    summariser = Scripted(GOOD)
    run(s, summariser)
    first = summariser.calls[0][0].split("\n")
    assert first == ["Avis fictif sur les zorbles", "REF-ALPHA-1", "03/04/2026",
                     "Un résumé inventé sur les zorbles et les quimbles."]


# ---- logs ----------------------------------------------------------------------------
def test_logs_carry_counts_only(s, configure, caplog):
    secret_reply = "Texte brillant sur les plinths, délai de 30 jours."
    with caplog.at_level(logging.DEBUG):
        run(s, Scripted(GOOD, secret_reply, RuntimeError("Un résumé inventé sur les zorbles")))
    text = "\n".join(r.getMessage() for r in caplog.records)
    for forbidden in (GOOD, secret_reply, "Un résumé inventé", "zorbles", "plinths", "REF-ALPHA-1"):
        assert forbidden not in text
    assert any("summaries=" in r.getMessage() for r in caplog.records)


def test_no_new_item_no_summary_call(s, configure):
    f = FakeFetcher({url(1): FetchNetwork(), url(2): FetchNetwork()})
    summariser = Scripted(GOOD)
    report = run(s, summariser, f=f)
    assert summariser.calls == [] and counters(report) == (0, 0, 0, 0)


# ---- the phase itself ----------------------------------------------------------------
def test_phase_submits_nothing_after_a_timeout_or_for_a_non_positive_wait():
    from modules.proc_watch.summary import SummaryPhase

    release = threading.Event()
    starts = []

    def slow(text, deadline_s):
        starts.append(text)
        release.wait(30)
        return "x"

    try:
        with SummaryPhase() as phase:
            assert phase.ask("a", slow, 0) == (None, "timeout") and starts == []
            assert phase.ask("b", slow, -1) == (None, "timeout") and starts == []
            assert phase.ask("c", slow, 0.2) == (None, "timeout")
            release.set()
            time.sleep(0.3)  # the worker is free again, yet a stopped phase submits nothing
            assert phase.ask("d", slow, 5) == (None, "timeout")
    finally:
        release.set()
    assert starts == ["c"]
