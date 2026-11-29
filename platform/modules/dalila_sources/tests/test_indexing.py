"""dalila_sources index gateway: redaction, fingerprint, reconcile. All data is invented."""
from datetime import UTC, datetime

import pytest

from modules.dalila_sources import indexing
from modules.dalila_sources.contract import COLLECTION, SourceSpec
from modules.dalila_sources.indexing import (
    REDACTION_SCHEME,
    GuardsRedactor,
    RedactionFailed,
    RedactionUnsafe,
    RetrievalIndexer,
    fingerprint,
    reconcile_source,
)
from modules.dalila_sources.settings import get_dalila_sources_settings
from modules.dalila_sources.store import MemorySourcesStore
from modules.dalila_sources.tests.fakes import FailingStore, FakeIndexer, FakeRedactor
from modules.guards import contract as guards
from modules.guards.contract import RedactionResult
from modules.inference.contract import NoModelAvailable
from modules.retrieval import contract as retrieval
from modules.retrieval.contract import RetrievalError

AT = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
URL = "https://example.org/guide"
OLD_URL = "https://example.org/old"
TEXT = "Premier paragraphe du guide.\n\nDeuxieme paragraphe du guide."
SEP_FILLER = "lorem ipsum dolor sit amet consectetur. "


def spec(sid="alpha", url=URL, title="Guide Alpha", level="public", kind="html") -> SourceSpec:
    return SourceSpec(id=sid, url=url, kind=kind, title=title, level=level)


def add_document(store, sid="alpha", url=URL, text=TEXT, state="ready", body="b1", content="c1", current=True):
    doc_id = store.insert_document(
        source_id=sid, fetched_url=url, body_sha256=body * 32 if len(body) == 2 else body.ljust(64, "0"),
        content_sha256=content.ljust(64, "0"), text=text, source_text=None, fetched_at=AT, final_url=url,
        gate_version="1", findings=[], state=state, open_findings=[])
    if current:
        store.set_current(sid, doc_id)
    return doc_id


@pytest.fixture
def store():
    s = MemorySourcesStore()
    s.upsert_sources([spec()], AT)
    return s


def run(store, indexer, redactor=None, sid="alpha"):
    """reconcile under the run lock, the way the reader calls it."""
    with store.run_lock() as held:
        assert held
        return reconcile_source(store, indexer, redactor or FakeRedactor(), sid, AT)


# ---- redaction through the real guards --------------------------------------------------------------------------

PERSONAL = "Contact M. Ahmed Ben Salah au +216 20 123 456, CIN 12345678, mail a.b@example.org, RNE 1234567A."


def test_personal_data_is_redacted_before_index(store):
    store.upsert_sources([spec(title="Guide de M. Karim Trabelsi")], AT)
    add_document(store, text=f"Debut.\n\n{PERSONAL}\n\nFin.")
    indexer = FakeIndexer(store)
    assert run(store, indexer, GuardsRedactor()) == "indexed"
    doc = indexer.documents[0]
    for value in ("Ahmed", "Salah", "20 123 456", "12345678", "a.b@example.org", "1234567A", "Trabelsi"):
        assert value not in doc.text
        assert value not in doc.title
    for placeholder in ("[NAME]", "[PHONE]", "[CIN]", "[EMAIL]", "[RNE]"):
        assert placeholder in doc.text
    assert "[NAME]" in doc.title
    assert doc.source == URL and doc.citation["url"] == URL


def test_placeholders_are_not_redetected():
    first = guards.redact_personal_data(PERSONAL)
    assert first.removed
    assert guards.redact_personal_data(first.text).removed == {}


def _across_cut(before: str, after: str) -> str:
    """A text whose first piece ends with `before` and whose second starts with `after`, split on a blank line."""
    head = (SEP_FILLER * 6000)[: GuardsRedactor.PIECE_MAX - len(before) - 10] + " " + before
    return head + "\n\n" + after + " " + SEP_FILLER * 50


def _exact_paragraphs(before: str, after: str) -> str:
    """Two paragraphs of exactly PIECE_MAX characters: the first ends with `before`, the second starts with `after`."""
    size = GuardsRedactor.PIECE_MAX
    first = (SEP_FILLER * (size // len(SEP_FILLER) + 1))[: size - len(before)] + before
    second = (after + " " + SEP_FILLER * (size // len(SEP_FILLER) + 1))[:size]
    assert len(first) == len(second) == size
    return first + "\n\n" + second


CUT_CASES = [
    # (before, after, digit or name fragments of the straddling value that must not survive)
    pytest.param("telephone +216 20 123", "456 ", ["456", "20 123"], id="audit_phone_exact_paragraphs"),
    pytest.param("CIN 1234", "5678 ", ["5678", "1234"], id="cin_4_4"),
    pytest.param("CIN 123", "45678 ", ["45678", "123"], id="cin_3_5"),
    pytest.param("RNE 123", "4567A ", ["4567A", "123"], id="rne_split"),
    pytest.param("telephone +216", " 20 123 456 ", ["20 123", "123 456"], id="phone_split_after_prefix"),
    pytest.param("telephone +216 20", " 123 456 ", ["123 456", "456"], id="phone_split_first_space"),
    pytest.param("telephone +216 20 123", " 456 ", ["456", "20 123"], id="phone_split_second_space"),
    pytest.param("Contact M.", "Ahmed Ben Salah ", ["Ahmed", "Salah"], id="honorific_then_name"),
    pytest.param("telephone 25, 555, 777", "suite ", ["25, 555", "555, 777"], id="list_phone_left_of_cut"),
    pytest.param("Contact", "25 | 555 | 777 ", ["25 | 555", "555 | 777"], id="list_phone_right_of_cut"),
    pytest.param("Ligne 12,", "25, 555, 777 ", ["555, 777"], id="list_window_right_of_cut"),
]


@pytest.mark.parametrize("make", [_across_cut, _exact_paragraphs], ids=["filler", "exact"])
@pytest.mark.parametrize("before,after,fragments", CUT_CASES)
def test_identifier_across_a_cut_never_indexed(make, before, after, fragments):
    text = make(before, after)
    try:
        out = GuardsRedactor().redact(text)
    except RedactionUnsafe:
        return
    for fragment in fragments:
        assert fragment not in out


def test_list_split_by_a_long_gap_across_a_cut_is_consistent():
    gap = " " * 1100
    text = _exact_paragraphs("Tel 25," + gap, "555, 777 ")
    out = GuardsRedactor().redact(text)
    assert "25," + gap in out
    assert "555, 777" in out
    cut = text.index("\n\n")
    window = text[max(0, cut - 1024) : cut + 2 + 1024]
    assert "phone" not in guards.redact_personal_data(window).removed


def test_space_gap_phone_probe_across_a_cut_is_consistent():
    gap = " " * 1100
    text = _exact_paragraphs("Tel 25" + gap, "555 777 ")
    try:
        out = GuardsRedactor().redact(text)
    except RedactionUnsafe:
        return
    assert ("25" + gap in out) == ("555 777" in out)


def test_raw_window_catches_what_the_pieces_alone_do_not():
    """The left piece alone redacts only `20 123` (another pattern); the right piece alone shows only `456`."""
    text = _exact_paragraphs("telephone +216 20 123", "456 ")
    with pytest.raises(RedactionUnsafe) as caught:
        GuardsRedactor().redact(text)
    assert caught.value.reason == "boundary_finding"


def test_ordinary_paragraph_cut_is_not_flagged():
    out = GuardsRedactor().redact(_across_cut("fin du paragraphe.", "Debut du suivant."))
    assert "Debut du suivant." in out


def test_cut_is_checked_with_a_window_on_both_sides(monkeypatch):
    """A value that only appears when both sides of a cut are read together is caught by the window."""
    def fake(text, known_names=None):
        found = {"cin": 1} if "SECRET1\n\nSECRET2" in text else {}
        return RedactionResult(text=text, removed=found)

    monkeypatch.setattr(indexing.guards, "redact_personal_data", fake)
    text = _across_cut("SECRET1", "SECRET2")
    with pytest.raises(RedactionUnsafe) as caught:
        GuardsRedactor().redact(text)
    assert caught.value.reason == "boundary_finding"


def test_window_width_is_1024_each_side(monkeypatch):
    seen = []

    def fake(text, known_names=None):
        seen.append(len(text))
        return RedactionResult(text=text, removed={})

    monkeypatch.setattr(indexing.guards, "redact_personal_data", fake)
    text = _across_cut("fin", "debut")
    GuardsRedactor().redact(text)
    assert len(seen) == 4  # two pieces, then the raw window and the redacted window
    assert seen[2] == seen[3] == 2 * GuardsRedactor.BOUNDARY_WINDOW + 2  # the separator is two newlines
    assert GuardsRedactor.BOUNDARY_WINDOW == 1_024 and GuardsRedactor.PIECE_MAX == 200_000


def test_cuts_fall_only_on_blank_lines(monkeypatch):
    pieces = []

    def fake(text, known_names=None):
        pieces.append(text)
        return RedactionResult(text=text, removed={})

    monkeypatch.setattr(indexing.guards, "redact_personal_data", fake)
    paragraph = ("mot " * 24_000)[:90_000]  # three of them: two fit in a piece, the third starts the next
    text = "\n\n".join([paragraph + "A", paragraph + "B", paragraph + "C"])
    out = GuardsRedactor().redact(text)
    assert out == text
    assert len(pieces[0]) <= GuardsRedactor.PIECE_MAX and pieces[0].endswith("B")
    assert pieces[1] == paragraph + "C"


def test_paragraph_over_cap_is_not_indexed(store):
    add_document(store, text="x" * (GuardsRedactor.PIECE_MAX + 1))
    indexer = FakeIndexer(store)
    assert run(store, indexer, GuardsRedactor()) == "redaction_unsafe"
    assert indexer.calls == []
    state = store.get_index_state("alpha")
    assert state.retrieval_state == "absent"
    assert state.blocked_fingerprint == fingerprint(store.get_source("alpha"), store.get_document(
        store.get_source("alpha").current_document_id))


def test_paragraph_exactly_at_cap_is_accepted(monkeypatch):
    monkeypatch.setattr(indexing.guards, "redact_personal_data",
                        lambda t, known_names=None: RedactionResult(text=t, removed={}))
    text = "x" * GuardsRedactor.PIECE_MAX
    assert GuardsRedactor().redact(text) == text


def test_guards_failure_indexes_nothing_and_is_retried(store, monkeypatch):
    add_document(store)

    def broken(text, known_names=None):
        raise guards.GuardsUnavailable("down")

    monkeypatch.setattr(indexing.guards, "redact_personal_data", broken)
    indexer = FakeIndexer(store)
    assert run(store, indexer, GuardsRedactor()) == "redaction_failed"
    assert indexer.calls == []
    assert store.get_index_state("alpha").blocked_fingerprint is None  # a failure is not blocked: retried
    monkeypatch.undo()
    assert run(store, indexer, GuardsRedactor()) == "indexed"
    assert indexer.index_calls == 1


def test_guards_exception_carries_class_name_only(monkeypatch):
    def broken(text, known_names=None):
        raise ValueError("secret page text")

    monkeypatch.setattr(indexing.guards, "redact_personal_data", broken)
    with pytest.raises(RedactionFailed) as caught:
        GuardsRedactor().redact("anything")
    assert str(caught.value) == "ValueError" and "secret" not in repr(caught.value)


def test_unsafe_is_not_retried_until_fingerprint_changes(store):
    add_document(store)
    indexer = FakeIndexer(store)
    unsafe = FakeRedactor("unsafe")
    assert run(store, indexer, unsafe) == "redaction_unsafe"
    assert len(unsafe.calls) == 1
    assert run(store, indexer, unsafe) == "redaction_unsafe"
    assert len(unsafe.calls) == 1  # not retried: guards was not called again
    store.upsert_sources([spec(title="Nouveau titre")], AT)  # the fingerprint changes
    assert run(store, indexer, FakeRedactor()) == "indexed"
    assert indexer.index_calls == 1
    assert store.get_index_state("alpha").blocked_fingerprint is None


# ---- index failures and bookkeeping ----------------------------------------------------------------------------

@pytest.mark.parametrize("error", [RetrievalError("x"), NoModelAvailable("x"), RuntimeError("x")])
def test_any_index_exception_is_index_failed(store, error):
    add_document(store)
    indexer = FakeIndexer(store, fail_index=1, index_error=error)
    assert run(store, indexer) == "index_failed"
    assert run(store, indexer) == "indexed"  # retried by the next run


def test_state_written_before_index(store):
    add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    during = indexer.seen[0]
    assert during.retrieval_state == "present" and during.indexed_fingerprint is None
    after = store.get_index_state("alpha")
    assert after.retrieval_state == "present"
    assert after.indexed_fingerprint == fingerprint(store.get_source("alpha"), store.get_document(
        store.get_source("alpha").current_document_id))
    assert after.indexed_document_id is not None


def test_index_exception_withdraws_what_may_be_there_and_is_retried(store):
    add_document(store)
    indexer = FakeIndexer(store, fail_index=1)
    assert run(store, indexer) == "index_failed"
    assert indexer.seen[1].retrieval_state == "withdrawal_pending"  # withdrawn in the same pass
    assert store.get_index_state("alpha").retrieval_state == "absent"
    assert run(store, indexer) == "indexed"


def _indexed(store, indexer):
    add_document(store)
    assert run(store, indexer) == "indexed"
    assert store.get_index_state("alpha").retrieval_state == "present"


def test_unsafe_level_change_leaves_no_copy(store):
    indexer = FakeIndexer(store)
    _indexed(store, indexer)
    store.upsert_sources([spec(level="internal")], AT)
    assert run(store, indexer, FakeRedactor("unsafe")) == "redaction_unsafe"
    assert indexer.withdraw_calls == 1
    assert store.get_index_state("alpha").retrieval_state == "absent"
    assert run(store, indexer, FakeRedactor("unsafe")) == "redaction_unsafe"  # blocked: still nothing, no new delete
    assert indexer.withdraw_calls == 1 and indexer.index_calls == 1


def test_failed_redaction_after_title_change_leaves_no_copy(store):
    indexer = FakeIndexer(store)
    _indexed(store, indexer)
    store.upsert_sources([spec(title="Autre titre")], AT)
    assert run(store, indexer, FakeRedactor("failed")) == "redaction_failed"
    assert indexer.withdraw_calls == 1
    assert store.get_index_state("alpha").retrieval_state == "absent"


def test_index_failure_after_content_change_leaves_no_copy(store):
    indexer = FakeIndexer(store)
    _indexed(store, indexer)
    add_document(store, body="b2", content="c2", text="Texte modifie.")
    indexer.fail_index = 1
    assert run(store, indexer) == "index_failed"
    assert indexer.withdraw_calls == 1
    assert store.get_index_state("alpha").retrieval_state == "absent"


def test_failed_delete_in_that_path_stays_pending_and_is_retried(store):
    indexer = FakeIndexer(store)
    _indexed(store, indexer)
    store.upsert_sources([spec(title="Autre titre")], AT)
    indexer.fail_withdraw = 1
    assert run(store, indexer, FakeRedactor("failed")) == "withdrawal_failed"  # takes precedence over the reason
    assert store.get_index_state("alpha").retrieval_state == "withdrawal_pending"
    assert run(store, indexer, FakeRedactor("failed")) == "redaction_failed"  # retried first, then the reason
    assert store.get_index_state("alpha").retrieval_state == "absent"
    assert indexer.withdraw_calls == 2


def test_bookkeeping_failure_after_index_still_withdrawn_later(store):
    add_document(store)
    indexer = FakeIndexer(store)
    failing = FailingStore(store, "mark_indexed")
    with store.run_lock():
        with pytest.raises(RuntimeError):
            reconcile_source(failing, indexer, FakeRedactor(), "alpha", AT)
    state = store.get_index_state("alpha")
    assert state.retrieval_state == "present" and state.indexed_fingerprint is None
    store.deactivate_missing([], AT)
    assert run(store, indexer) == "withdrawn"
    assert indexer.withdraw_calls == 1
    assert store.get_index_state("alpha").retrieval_state == "absent"


def test_unchanged_source_is_not_reindexed(store):
    add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    assert run(store, indexer) == "none"
    assert indexer.index_calls == 1


# ---- withdrawal ------------------------------------------------------------------------------------------------

def _indexed_then_url_changed(store, indexer):
    add_document(store)
    assert run(store, indexer) == "indexed"
    store.upsert_sources([spec(url="https://example.org/new")], AT)  # clears current, marks pending
    assert store.get_index_state("alpha").retrieval_state == "withdrawal_pending"


def test_pending_withdrawal_runs_before_index(store):
    indexer = FakeIndexer(store)
    _indexed_then_url_changed(store, indexer)
    add_document(store, url="https://example.org/new", body="b2", content="c2")
    assert run(store, indexer) == "indexed"
    assert [kind for kind, _ in indexer.calls] == ["index", "withdraw", "index"]
    assert indexer.seen[1].retrieval_state == "withdrawal_pending"


def test_pending_withdrawal_does_not_depend_on_redaction(store):
    indexer = FakeIndexer(store)
    _indexed_then_url_changed(store, indexer)
    add_document(store, url="https://example.org/new", body="b2", content="c2")
    redactor = FakeRedactor("failed")
    assert run(store, indexer, redactor) == "redaction_failed"
    assert indexer.withdraw_calls == 1
    assert store.get_index_state("alpha").retrieval_state == "absent"


def test_failed_withdrawal_blocks_index(store):
    indexer = FakeIndexer(store)
    _indexed_then_url_changed(store, indexer)
    add_document(store, url="https://example.org/new", body="b2", content="c2")
    indexer.fail_withdraw = 1
    redactor = FakeRedactor()
    assert run(store, indexer, redactor) == "withdrawal_failed"
    assert indexer.index_calls == 1  # only the first, original index
    assert redactor.calls == []
    assert store.get_index_state("alpha").retrieval_state == "withdrawal_pending"
    assert run(store, indexer, redactor) == "indexed"  # retried, then indexed
    assert store.get_index_state("alpha").retrieval_state == "present"


def test_absent_is_written_only_after_a_confirmed_delete(store):
    indexer = FakeIndexer(store)
    _indexed_then_url_changed(store, indexer)
    indexer.fail_withdraw = 1
    assert run(store, indexer) == "withdrawal_failed"
    assert store.get_index_state("alpha").retrieval_state == "withdrawal_pending"
    assert run(store, indexer) == "withdrawn"
    assert store.get_index_state("alpha").retrieval_state == "absent"


def test_inactive_source_is_withdrawn(store):
    add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    store.deactivate_missing([], AT)
    assert run(store, indexer) == "withdrawn"
    assert run(store, indexer) == "none"
    assert indexer.withdraw_calls == 1


def test_withdrawal_failure_for_inactive_source_is_retried(store):
    add_document(store)
    indexer = FakeIndexer(store, fail_withdraw=2)
    run(store, indexer)
    store.deactivate_missing([], AT)
    assert run(store, indexer) == "withdrawal_failed"
    assert run(store, indexer) == "withdrawal_failed"
    assert run(store, indexer) == "withdrawn"


@pytest.mark.parametrize("state", ["flagged", "rejected"])
def test_document_not_ready_is_not_indexed_and_is_withdrawn(store, state):
    doc_id = add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    store.set_version_state(doc_id, state, [], "1", None)
    assert store.get_index_state("alpha").retrieval_state == "withdrawal_pending"
    assert run(store, indexer) == "withdrawn"
    assert indexer.index_calls == 1


def test_flagged_document_is_never_indexed(store):
    add_document(store, state="flagged")
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "none"
    assert indexer.calls == []


def test_document_from_old_url_is_not_indexed(store):
    store.upsert_sources([spec(url="https://example.org/new")], AT)
    add_document(store, url=OLD_URL)  # current, ready, but fetched from another link
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "none"
    assert indexer.calls == []


def test_document_from_old_url_is_withdrawn_if_present(store):
    add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    store._sources["alpha"]["url"] = "https://example.org/new"  # a state the store prevents: reconcile re-checks anyway
    assert run(store, indexer) == "withdrawn"


def test_reconcile_refuses_without_lock(store):
    add_document(store)
    indexer = FakeIndexer(store)
    with pytest.raises(RuntimeError, match="run lock not held"):
        reconcile_source(store, indexer, FakeRedactor(), "alpha", AT)
    assert indexer.calls == []


def test_fake_indexer_fails_the_test_on_rule_breaks(store):
    indexer = FakeIndexer(store)
    doc = retrieval.Document(id="alpha", collection=COLLECTION, source=URL, text="x")
    with pytest.raises(pytest.fail.Exception):  # no lock
        indexer.index(doc)
    with store.run_lock():
        with pytest.raises(pytest.fail.Exception):  # no current document
            indexer.index(doc)
        add_document(store, state="flagged")
        with pytest.raises(pytest.fail.Exception):  # not ready
            indexer.index(doc)
    with pytest.raises(pytest.fail.Exception):
        indexer.withdraw("alpha")


# ---- fingerprint -----------------------------------------------------------------------------------------------

def test_fingerprint_changes_with_each_field(store):
    add_document(store)
    source = store.get_source("alpha")
    document = store.get_document(source.current_document_id)
    base = fingerprint(source, document)
    assert len(base) == 64
    assert fingerprint(source, document) == base
    assert fingerprint(source.model_copy(update={"url": "https://example.org/other"}), document) != base
    assert fingerprint(source.model_copy(update={"title": "Autre"}), document) != base
    assert fingerprint(source.model_copy(update={"level": "internal"}), document) != base
    assert fingerprint(source, document.model_copy(update={"content_sha256": "f" * 64})) != base
    monkey_scheme = indexing.REDACTION_SCHEME
    try:
        indexing.REDACTION_SCHEME = monkey_scheme + "x"
        assert fingerprint(source, document) != base
    finally:
        indexing.REDACTION_SCHEME = monkey_scheme
    assert REDACTION_SCHEME == "guards.redact_personal_data/3"


def test_fingerprint_ignores_body_hash_and_state(store):
    add_document(store)
    source = store.get_source("alpha")
    document = store.get_document(source.current_document_id)
    assert fingerprint(source, document.model_copy(update={"body_sha256": "e" * 64, "state": "flagged"})) == \
        fingerprint(source, document)


def test_title_and_level_changes_reindex(store):
    add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    store.upsert_sources([spec(title="Autre titre")], AT)
    assert run(store, indexer) == "indexed"
    store.upsert_sources([spec(title="Autre titre", level="internal")], AT)
    assert run(store, indexer) == "indexed"
    assert indexer.documents[-1].level == "internal" and indexer.documents[-1].title == "Autre titre"
    assert indexer.index_calls == 3


def test_new_content_hash_reindexes_and_same_content_does_not(store):
    add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    add_document(store, body="b2", content="c1")  # new body, same visible text
    assert run(store, indexer) == "none"
    add_document(store, body="b3", content="c3", text="Autre texte.")
    assert run(store, indexer) == "indexed"
    assert indexer.documents[-1].text == "Autre texte."


# ---- what is handed to retrieval ------------------------------------------------------------------------------

def test_document_handed_to_retrieval(store):
    doc_id = add_document(store)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    doc = indexer.documents[0]
    assert (doc.id, doc.collection, doc.source, doc.level) == ("alpha", COLLECTION, URL, "public")
    assert doc.text == TEXT and doc.title == "Guide Alpha"
    assert doc.citation["url"] == URL and doc.citation["source_id"] == "alpha"
    assert doc.citation["content_sha256"] == "c1".ljust(64, "0") and "final_url" not in doc.citation
    assert doc.citation["fetched_at"] == AT.isoformat()
    assert doc.metadata == {"source_id": "alpha", "kind": "html"}
    assert store.get_source("alpha").indexed_document_id == doc_id


def test_final_url_is_cited_when_it_differs(store):
    doc_id = store.insert_document(
        source_id="alpha", fetched_url=URL, body_sha256="a" * 64, content_sha256="b" * 64, text=TEXT,
        source_text=None, fetched_at=AT, final_url="https://example.org/moved", gate_version="1", findings=[],
        state="ready", open_findings=[])
    store.set_current("alpha", doc_id)
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "indexed"
    assert indexer.documents[0].citation["url"] == URL
    assert indexer.documents[0].citation["final_url"] == "https://example.org/moved"


def test_redacted_text_and_title_are_what_is_indexed(store):
    add_document(store, text="alpha beta")
    indexer = FakeIndexer(store)
    assert run(store, indexer, FakeRedactor(transform=str.upper)) == "indexed"
    assert indexer.documents[0].text == "ALPHA BETA" and indexer.documents[0].title == "GUIDE ALPHA"


def test_invalid_retrieval_document_is_index_failed_without_bookkeeping(store):
    add_document(store, text="   ")  # blank text is refused by the retrieval model
    indexer = FakeIndexer(store)
    assert run(store, indexer) == "index_failed"
    assert indexer.calls == []
    assert store.get_index_state("alpha").retrieval_state == "absent"


# ---- default indexer and default store ------------------------------------------------------------------------

def test_default_indexer_goes_through_retrieval_contract(monkeypatch):
    calls = []
    monkeypatch.setattr(retrieval, "index", lambda docs: calls.append(("index", docs)))
    monkeypatch.setattr(retrieval, "delete_documents", lambda coll, ids: calls.append(("delete", coll, ids)))
    doc = retrieval.Document(id="alpha", collection=COLLECTION, source=URL, text="x")
    indexer = RetrievalIndexer()
    indexer.index(doc)
    indexer.withdraw("alpha")
    assert calls == [("index", [doc]), ("delete", COLLECTION, ["alpha"])]


def test_default_store_is_a_memory_singleton_until_reset(monkeypatch):
    monkeypatch.setenv("DALILA_SOURCES_STORE", "memory")
    get_dalila_sources_settings.cache_clear()
    try:
        indexing._reset_memory_store()
        first = indexing.default_store()
        assert isinstance(first, MemorySourcesStore) and indexing.default_store() is first
        indexing._reset_memory_store()
        assert indexing.default_store() is not first
    finally:
        indexing._reset_memory_store()
        get_dalila_sources_settings.cache_clear()


def test_default_store_db_is_the_sql_store(monkeypatch):
    from modules.dalila_sources.adapters.sql import SqlSourcesStore
    monkeypatch.setenv("DALILA_SOURCES_STORE", "db")
    get_dalila_sources_settings.cache_clear()
    try:
        assert isinstance(indexing.default_store(), SqlSourcesStore)
    finally:
        get_dalila_sources_settings.cache_clear()
