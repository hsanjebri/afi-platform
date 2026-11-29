"""The recorder redacts before storage and fails closed: every refusal drops the capture, with its reason."""
import logging

import pytest

from modules.inference.recording import AsyncRecorder, Capture, DisabledRecorder
from modules.inference.recording_store import MemoryRecordingStore
from modules.inference.tests.guards_double import MemoryGuards

NAME = "Karim Ben Salah"
BIDDER = "Societe Alpha"
PROMPT = "PROMPT-SECRET-77"
REPLY = "REPLY-SECRET-88"


class LeakyGuards(MemoryGuards):
    """Redaction that removes nothing, so the real scanner meets the personal data."""

    def redact(self, text, known_names):
        self._count("redact")
        from modules.guards.contract import RedactionResult
        return RedactionResult(text=text, removed={})


def capture(**kw) -> Capture:
    base = dict(trace_id="a" * 32, task="proc.gen", operation="generate", level="internal",
                messages=(("user", f"{PROMPT} about {NAME}", "internal"),), reply=f"{REPLY} for {NAME}",
                persons=(NAME,), model="fake.a", provider="fake", input_tokens=3, output_tokens=2, latency_ms=9)
    return Capture(**{**base, **kw})


@pytest.fixture
def make():
    made = []

    def build(guards=None, store=None, **kw):
        store = store if store is not None else MemoryRecordingStore()
        recorder = AsyncRecorder(store, guards or MemoryGuards(), **kw)
        made.append(recorder)
        return recorder, store

    yield build
    for recorder in made:
        recorder.close()


def settle(recorder):
    assert recorder.flush(5)
    return recorder.stats()


def test_one_character_known_value_drops_capture(make):
    recorder, store = make()
    recorder.record(capture(persons=("K",)))
    stats = settle(recorder)
    assert stats.reasons == {"known_value_too_short": 1} and stats.stored == 0 and store.list() == []


def test_two_characters_is_kept(make):
    recorder, store = make()
    recorder.record(capture(persons=("Ka",), messages=(("user", "hello Ka", "internal"),), reply="ok"))
    stats = settle(recorder)
    assert stats.stored == 1 and stats.dropped == 0 and len(store.list()) == 1


def test_personal_finding_drops_capture(make):
    recorder, store = make(LeakyGuards())
    recorder.record(capture(reply="call +216 98 123 456 now", persons=()))
    stats = settle(recorder)
    assert stats.reasons == {"personal_data_found": 1} and store.list() == []


def test_scan_failure_drops_capture(make):
    guards = MemoryGuards()
    guards.scan_failure_codes = [["scanner_error"]]
    recorder, store = make(guards)
    recorder.record(capture())
    assert settle(recorder).reasons == {"scan_failed": 1} and store.list() == []


def test_redaction_refusal_drops_capture(make):
    guards = MemoryGuards()
    guards.refuse_redact = True
    recorder, store = make(guards)
    recorder.record(capture())
    assert settle(recorder).reasons == {"redact_refused": 1} and store.list() == []


class BrokenStore(MemoryRecordingStore):
    def save(self, call):
        raise RuntimeError("down")


def test_exception_drops_capture_and_counts_reason(make):
    recorder, _ = make(store=BrokenStore())
    recorder.record(capture())
    stats = settle(recorder)
    assert stats.reasons == {"error": 1} and stats.stored == 0 and stats.queued == 1


def test_record_never_raises_to_caller(make):
    recorder, _ = make(store=BrokenStore(), queue_max=1)
    for index in range(20):
        recorder.record(capture(trace_id=f"{index:032d}"))  # the queue overflows and the store fails
    stats = settle(recorder)
    assert stats.stored == 0 and stats.dropped == 20 - stats.queued + stats.reasons.get("error", 0)
    assert set(stats.reasons) <= {"error", "queue_full"}
    recorder.close()
    recorder.record(capture())  # closed: ignored, still no exception


def test_stored_level_is_highest_of_call_and_scan(make):
    recorder, store = make(LeakyGuards())
    recorder.record(capture(level="internal", persons=(), bidders=(BIDDER,),
                            messages=(("user", f"offer of {BIDDER}", "internal"),), reply="noted"))
    assert settle(recorder).stored == 1
    assert store.list()[0].level == "confidential"  # the scan found a bidder name the call did not declare
    recorder2, store2 = make()
    recorder2.record(capture(level="confidential", persons=(), reply="fine", messages=(("user", "plain", None),)))
    settle(recorder2)
    assert store2.list()[0].level == "confidential"


def test_redacted_request_and_reply_contain_no_known_name(make):
    recorder, store = make()
    recorder.record(capture(options=(f"{NAME} wins", "nobody"),))
    assert settle(recorder).stored == 1
    (row,) = store.list()
    blob = " ".join([m.content for m in row.request] + row.options + [row.reply])
    assert NAME not in blob and PROMPT in blob and REPLY in blob
    assert row.request[0].level == "internal" and row.usage.input_tokens == 3


def test_repr_and_logs_never_contain_prompt_or_reply(make, caplog):
    caplog.set_level(logging.DEBUG)
    cap = capture(persons=("K",))
    assert PROMPT not in repr(cap) and REPLY not in repr(cap) and NAME not in repr(cap)
    recorder, _ = make()
    recorder.record(cap)
    settle(recorder)
    assert PROMPT not in caplog.text and REPLY not in caplog.text and NAME not in caplog.text
    assert "known_value_too_short" in caplog.text


def test_flush_and_close_drain_the_queue(make):
    recorder, store = make()
    for index in range(5):
        recorder.record(capture(trace_id=f"{index:032d}", persons=(), messages=(("user", "x", None),), reply="y"))
    recorder.close()
    assert len(store.list()) == 5


def test_disabled_recorder_counts_nothing():
    recorder = DisabledRecorder()
    recorder.record(capture())
    assert recorder.stats().queued == 0 and recorder.flush() is True
