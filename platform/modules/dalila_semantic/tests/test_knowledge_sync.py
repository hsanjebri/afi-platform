"""The dump-knowledge sync: reviewed rows in, at `confidential`; rows that left withdrawn; state written last."""
import hashlib
import json
import logging

import pytest
from pydantic import BaseModel, ValidationError

from modules.dalila_semantic import knowledge_sync
from modules.dalila_semantic.contract import DUMP_KNOWLEDGE_COLLECTION
from modules.dalila_semantic.ports import IndexState, StateUnavailable
from modules.dalila_semantic.tests.fakes import (
    FAKE_EMAIL, FAKE_PHONE, FakeExport, FakeRetrieval, FakeStateStore, failing_redact, knowledge_entry,
    knowledge_export, make_knowledge_ports,
)
from modules.inference.contract import InferenceError
from modules.retrieval.contract import RetrievalError


def _sync(*entries, force=False, run="run-1", held=None, retrieval=None, state=None, export=None, **kwargs):
    retrieval = retrieval or FakeRetrieval()
    state = state or FakeStateStore()
    export = export or FakeExport(knowledge_export(*entries, run=run, held=held))
    ports = make_knowledge_ports(export=export, retrieval=retrieval, state=state, **kwargs)
    return knowledge_sync.sync_knowledge(force=force, ports=ports), retrieval, state


def _documents(retrieval):
    return [doc for batch in retrieval.indexed for doc in batch]


def _previous(*ids, version="old"):
    return FakeStateStore(IndexState(version=version, document_ids=tuple(f"knowledge/{i}" for i in ids),
                                     concepts=len(ids), documents=len(ids), synced_at=None))  # type: ignore[arg-type]


def test_entries_indexed_confidential():
    report, retrieval, state = _sync(knowledge_entry(1), knowledge_entry(2))
    docs = _documents(retrieval)
    assert report.status == "indexed" and report.documents == 2 and report.deleted == 0
    assert [d.id for d in docs] == ["knowledge/1", "knowledge/2"]
    assert {d.level for d in docs} == {"confidential"}
    assert {d.collection for d in docs} == {DUMP_KNOWLEDGE_COLLECTION}
    assert state.state.document_ids == ("knowledge/1", "knowledge/2") and state.state.concepts == 2


def test_document_content_and_version():
    report, retrieval, _ = _sync(knowledge_entry(7, question="Q ?", answer="A.", keywords="k1, k2"))
    doc = _documents(retrieval)[0]
    assert (doc.title, doc.text, doc.source) == ("Q ?", "A.\nk1, k2", "dalila_data.chatbot_knowledge#7")
    assert doc.metadata == {"entry_id": 7, "lang": "fr"}
    expected = hashlib.sha256(json.dumps(["run-1", [[7, f"{7:064x}"]]], separators=(",", ":")).encode()).hexdigest()
    assert report.version == expected


def test_citation_keys_exact_and_no_person_link():
    _, retrieval, _ = _sync(knowledge_entry(3))
    citation = _documents(retrieval)[0].citation
    assert set(citation) == {"table", "id", "import_run_id", "content_sha256", "reviewed_on", "kind"}
    assert citation == {"table": "chatbot_knowledge", "id": 3, "import_run_id": "run-1",
                        "content_sha256": f"{3:064x}", "reviewed_on": "2026-12-01", "kind": "internal"}
    assert not {"source_log_id", "created_by", "nb_utilisations"} & set(citation)


def test_title_and_text_redacted_again():
    leaky = knowledge_entry(1, question=f"Appelez {FAKE_PHONE}", answer=f"ecrire a {FAKE_EMAIL}",
                            keywords=f"tel {FAKE_PHONE}")
    _, retrieval, _ = _sync(leaky)
    doc = _documents(retrieval)[0]
    assert "[PHONE]" in doc.title and "[EMAIL]" in doc.text and "[PHONE]" in doc.text
    for banned in (FAKE_PHONE, FAKE_EMAIL):
        assert banned not in doc.title + doc.text


def test_entry_with_other_level_refused():
    odd = knowledge_entry(1).model_copy(update={"level": "internal"})  # model_copy skips validation
    report, retrieval, _ = _sync(odd, knowledge_entry(2))
    assert [d.id for d in _documents(retrieval)] == ["knowledge/2"]
    assert report.held == {"refused": 1}


def test_entry_blank_after_second_pass_is_skipped_and_counted():
    report, retrieval, _ = _sync(knowledge_entry(1, question="   "), knowledge_entry(2),
                                 held={"pending_review": 3})
    assert [d.id for d in _documents(retrieval)] == ["knowledge/2"]
    assert report.held == {"pending_review": 3, "refused": 1}


def test_row_leaving_export_is_withdrawn():
    report, retrieval, state = _sync(knowledge_entry(1), state=_previous(1, 2))
    assert retrieval.deleted == [(DUMP_KNOWLEDGE_COLLECTION, ["knowledge/2"])]
    assert report.status == "indexed" and report.deleted == 1
    assert state.state.document_ids == ("knowledge/1",)


def test_empty_export_withdraws_all():
    report, retrieval, state = _sync(state=_previous(1, 2, 3))
    assert retrieval.indexed == []
    assert retrieval.deleted == [(DUMP_KNOWLEDGE_COLLECTION, ["knowledge/1", "knowledge/2", "knowledge/3"])]
    assert (report.status, report.documents, report.deleted) == ("indexed", 0, 3)
    assert state.state.document_ids == ()


def test_empty_export_with_no_state_indexes_nothing():
    report, retrieval, state = _sync()
    assert (report.status, report.documents, report.deleted) == ("indexed", 0, 0)
    assert retrieval.indexed == [] and retrieval.deleted == [] and len(state.writes) == 1


def test_same_version_up_to_date_and_force_reindexes():
    first, _, state = _sync(knowledge_entry(1))
    again, retrieval, _ = _sync(knowledge_entry(1), state=state)
    assert again.status == "up_to_date" and again.version == first.version and again.documents == 1
    assert retrieval.indexed == [] and retrieval.deleted == []
    forced, retrieval, _ = _sync(knowledge_entry(1), state=state, force=True)
    assert forced.status == "indexed" and len(_documents(retrieval)) == 1


def test_changed_hash_changes_version():
    first, _, _ = _sync(knowledge_entry(1))
    second, _, _ = _sync(knowledge_entry(1, content_sha256="f" * 64))
    other_run, _, _ = _sync(knowledge_entry(1), run="run-2")
    assert len({first.version, second.version, other_run.version}) == 3


def test_not_imported_deletes_nothing():
    report, retrieval, state = _sync(knowledge_entry(1), run=None, state=_previous(1, 2))
    assert report.status == "not_imported"
    assert retrieval.indexed == [] and retrieval.deleted == [] and state.writes == []


@pytest.mark.parametrize("error", [RuntimeError("schema not migrated"), ValueError("bad file")])
def test_export_failure_indexes_and_deletes_nothing(error):
    report, retrieval, state = _sync(export=FakeExport(error=error), state=_previous(1))
    assert (report.status, report.reason) == ("failed", "source_unavailable")
    assert retrieval.indexed == [] and retrieval.deleted == [] and state.writes == []


def test_redaction_failure_indexes_nothing():
    report, retrieval, state = _sync(knowledge_entry(1), knowledge_entry(2), redact=failing_redact,
                                     state=_previous(9))
    assert (report.status, report.reason) == ("failed", "redaction_failed")
    assert retrieval.indexed == [] and retrieval.deleted == [] and state.writes == []


@pytest.mark.parametrize("error,reason", [
    (InferenceError("x"), "embedding_unavailable"), (RetrievalError("x"), "index_unavailable")])
def test_state_written_last(error, reason):
    retrieval = FakeRetrieval()
    retrieval.index_error = error
    report, _, state = _sync(knowledge_entry(1), retrieval=retrieval, state=_previous(2))
    assert (report.status, report.reason) == ("failed", reason)
    assert state.writes == []  # state unchanged, so the next run withdraws and indexes again


def test_state_not_written_when_delete_fails():
    class Failing(FakeRetrieval):
        def delete_documents(self, collection, document_ids):
            raise RetrievalError("x")

    report, _, state = _sync(knowledge_entry(1), retrieval=Failing(), state=_previous(1, 2))
    assert report.reason == "index_unavailable" and state.writes == []


def test_validation_error_is_index_unavailable():
    class _M(BaseModel):
        x: int

    try:
        _M(x="no")  # type: ignore[arg-type]
    except ValidationError as exc:
        invalid = exc
    retrieval = FakeRetrieval()
    retrieval.index_error = invalid
    report, _, _ = _sync(knowledge_entry(1), retrieval=retrieval)
    assert report.reason == "index_unavailable"


def test_state_unavailable_is_reported():
    state = FakeStateStore()
    state.unavailable = True
    report, retrieval, _ = _sync(knowledge_entry(1), state=state)
    assert (report.status, report.reason) == ("failed", "state_unavailable") and retrieval.indexed == []


def test_busy_when_lock_held():
    export = FakeExport(knowledge_export(knowledge_entry(1)))
    report, retrieval, _ = _sync(export=export, state=FakeStateStore(held=True))
    assert report.status == "busy" and export.calls == 0 and retrieval.indexed == []


def test_batches_are_bounded():
    entries = [knowledge_entry(i) for i in range(1, knowledge_sync.BATCH_SIZE + 2)]
    _, retrieval, _ = _sync(*entries)
    assert [len(b) for b in retrieval.indexed] == [knowledge_sync.BATCH_SIZE, 1]


def test_logs_hold_no_text(caplog):
    caplog.set_level(logging.DEBUG)
    secret = "zzsecretword"
    entry = knowledge_entry(1, question=f"{secret} q", answer=f"{secret} {FAKE_PHONE}", keywords=secret)
    _sync(entry)
    _sync(entry, redact=failing_redact)
    _sync(export=FakeExport(error=RuntimeError(secret)))
    assert "knowledge sync status=" in caplog.text
    for text in (secret, FAKE_PHONE):
        assert text not in caplog.text
