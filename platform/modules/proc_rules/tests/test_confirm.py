"""Confirmation service: checked against the corpus, row first, audit derived from the row and repaired."""
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from modules.audit import contract as audit
from modules.proc_rules import citations, confirm, confirmations
from modules.proc_rules.citations import citation_state
from modules.proc_rules.confirm import ConfirmationRefused, confirm_rule, list_rule_states
from modules.proc_rules.tests.helpers import invented_corpus, own_catalogue, real_catalogue

RID = "rule_test"
PLATFORM = Path(__file__).parents[3]


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def entries(rule_id: str = RID) -> list[audit.AuditEvent]:
    return [e for e in audit.list_events(f"rule:{rule_id}") if e.action == "proc_rules.rule_confirmed"]


def refused(reason: str, *args, **kwargs):
    kwargs.setdefault("attested", True)
    with pytest.raises(ConfirmationRefused) as exc:
        confirm_rule(*args, **kwargs)
    assert exc.value.reason == reason
    assert confirmations.store().list() == []
    assert entries() == []
    return exc.value


def test_confirmation_records_named_person_and_audit_event():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    at = datetime(2026, 3, 2, 10, 30, tzinfo=UTC)
    row, state = confirm_rule(RID, text_id, version, "  Personne Inventee ", attested=True, at=at, cat=cat)
    assert (row.id, row.confirmed_by, row.confirmed_at, row.article, row.text_id) == (
        1, "Personne Inventee", at, "53", text_id)
    assert state.status == "active" and state.version == version and state.missing == []
    [event] = entries()
    assert event.dedupe_key == "proc_rules:rule_confirmation:1"
    assert (event.actor, event.actor_kind, event.at) == ("Personne Inventee", "user", at)
    assert event.validation.by == "Personne Inventee" and event.validation.at == at
    assert event.validation.decision == "confirmed"
    assert event.human_confirmed
    assert event.details["repaired"] is False and event.details["confirmation_id"] == 1


def test_confirm_clears_the_citation_cache(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    calls = []
    monkeypatch.setattr(citations, "clear_cache", lambda: calls.append(1))
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert calls == [1]


@pytest.mark.parametrize("who", ["", "   ", "a", " b ", "system", "Agent", "  Claude ", "LLM", "Rassed", "bot",
                                 "API", "Cron", "worker", "TEST", "Automatic"])
def test_machine_identity_is_refused(who):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    refused("confirmer_not_a_person", RID, text_id, version, who, cat=cat)


def test_confirm_refused_without_attestation():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    refused("attestation_missing", RID, text_id, version, "Personne Inventee", attested=False, cat=cat)


def test_audit_failure_then_repair_completes_with_same_person_and_time(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    real_record = audit.record
    state = {"fail": True}

    def flaky(event):
        if state["fail"]:
            state["fail"] = False
            raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")
        return real_record(event)

    monkeypatch.setattr(audit, "record", flaky)
    with pytest.raises(audit.AuditWriteFailed):
        confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    [row] = confirmations.store().list()
    assert entries() == []
    assert citation_state(RID, cat).status == "active"  # the row is the fact

    assert confirm.repair_confirmation_audit() == 1
    [event] = entries()
    assert event.actor == row.confirmed_by == event.validation.by
    assert event.at == row.confirmed_at == event.validation.at
    assert event.details["repaired"] is True
    assert confirm.repair_confirmation_audit() == 0  # idempotent
    assert len(entries()) == 1


def test_next_confirmation_by_the_same_person_completes_a_missing_entry(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    real_record = audit.record
    monkeypatch.setattr(audit, "record", lambda e: (_ for _ in ()).throw(
        audit.AuditWriteFailed(e.action, e.target, e.dedupe_key, "OperationalError")))
    with pytest.raises(audit.AuditWriteFailed):
        confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    first = confirmations.store().list()[0]
    monkeypatch.setattr(audit, "record", real_record)
    row, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert row == first  # same row: first time and id kept
    [event] = entries()
    assert event.at == first.confirmed_at


def test_storage_failure_stores_and_audits_nothing(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    store = confirmations.store()

    def boom(_row):
        raise RuntimeError("storage down")

    monkeypatch.setattr(store, "add", boom)
    with pytest.raises(RuntimeError, match="storage down"):
        confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    monkeypatch.undo()
    assert store.list() == []
    assert entries() == []
    assert citation_state(RID, cat).status == "to_confirm"


def test_two_people_confirming_concurrently_give_two_rows_and_two_matching_entries():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def work(person: str) -> None:
        try:
            barrier.wait(timeout=10)
            confirm_rule(RID, text_id, version, person, attested=True, cat=cat)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(p,)) for p in ("Personne Une", "Personne Deux")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    rows = confirmations.store().list(RID)
    assert len(rows) == 2 and {r.confirmed_by for r in rows} == {"Personne Une", "Personne Deux"}
    events = {e.dedupe_key: e for e in entries()}
    assert set(events) == {f"proc_rules:rule_confirmation:{r.id}" for r in rows}
    for r in rows:
        e = events[f"proc_rules:rule_confirmation:{r.id}"]
        assert (e.actor, e.at, e.validation.by, e.validation.at) == (
            r.confirmed_by, r.confirmed_at, r.confirmed_by, r.confirmed_at)
    assert citation_state(RID, cat).confirmation == max(rows, key=lambda r: r.id)


def test_latest_confirmation_is_the_effective_one():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    confirm_rule(RID, text_id, version, "Personne Une", attested=True, cat=cat)
    row2, state = confirm_rule(RID, text_id, version, "Personne Deux", attested=True, cat=cat)
    assert row2.id == 2 and state.confirmation.id == 2 and state.confirmation.confirmed_by == "Personne Deux"


def test_retry_by_the_same_person_is_one_row_one_entry():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    first, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True,
                            at=datetime(2026, 3, 2, tzinfo=UTC), cat=cat)
    again, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True,
                            at=datetime(2026, 4, 2, tzinfo=UTC), cat=cat)
    assert again == first
    assert len(confirmations.store().list()) == 1
    assert len(entries()) == 1


def test_audit_entry_carries_no_legal_text():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    [event] = entries()
    dump = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
    assert "Phrase inventée" not in dump and "Article 53" not in dump
    assert not {"name", "note", "comment", "text", "heading"} & set(event.details)
    assert set(event.details) == {"confirmation_id", "fingerprint", "text_id", "article", "version", "repaired"}


def test_confirm_refused_on_fictitious_version():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], fictitious=True)
    refused("fictitious_version", RID, text_id, version, "Personne Inventee", cat=cat)
    assert citation_state(RID, cat).status == "to_confirm"


@pytest.mark.parametrize("bad", [None, "periode", "", 3])
def test_confirm_refused_on_invalid_reading(bad):
    cat = own_catalogue(reading=bad)
    text_id, version = invented_corpus(["53"])
    err = refused("pending_fields:reading", RID, text_id, version, "Personne Inventee", cat=cat)
    assert "reading" in err.reason


def test_confirm_refused_on_reading_still_to_confirm():
    cat = own_catalogue(reading="to_confirm")
    text_id, version = invented_corpus(["53"])
    refused("pending_fields:reading", RID, text_id, version, "Personne Inventee", cat=cat)


def test_confirm_refused_pending_fields_lists_every_field():
    cat = own_catalogue(days="to_confirm", reading="to_confirm")
    text_id, version = invented_corpus(["53"])
    refused("pending_fields:days,reading", RID, text_id, version, "Personne Inventee", cat=cat)


def test_confirm_refused_unknown_rule():
    text_id, version = invented_corpus(["53"])
    refused("unknown_rule", "rule_nowhere", text_id, version, "Personne Inventee", cat=own_catalogue())


def test_confirm_refused_not_a_legal_rule():
    cat = real_catalogue()
    text_id, version = invented_corpus(["53"])
    for rid in ("offer_validity_j120", "late_penalty"):
        with pytest.raises(ConfirmationRefused) as exc:
            confirm_rule(rid, text_id, version, "Personne Inventee", attested=True, cat=cat)
        assert exc.value.reason == "not_a_legal_rule"
    assert confirmations.store().list() == []


def test_confirm_refused_rule_inactive():
    cat = own_catalogue(status="inactive_until_afi_note")
    text_id, version = invented_corpus(["53"])
    refused("rule_inactive", RID, text_id, version, "Personne Inventee", cat=cat)


@pytest.mark.parametrize("citation", [{"text": "decree", "article": None}, {"text": "decree", "article": "Art. x"},
                                      {"text": "decree"}, None])
def test_confirm_refused_citation_article_missing(citation):
    cat = own_catalogue(citation=citation)
    text_id, version = invented_corpus(["53"])
    refused("citation_article_missing", RID, text_id, version, "Personne Inventee", cat=cat)


def test_confirm_refused_not_in_corpus():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    refused("not_in_corpus", RID, "texte-inconnu", version, "Personne Inventee", cat=cat)
    refused("not_in_corpus", RID, text_id, "v9", "Personne Inventee", cat=cat)
    other, other_version = invented_corpus(["54"])  # a text that lacks the cited article
    refused("not_in_corpus", RID, other, other_version, "Personne Inventee", cat=cat)


@pytest.mark.parametrize("label,rank", [("recommendation", "guide"), ("legal", "circular"), ("recommendation", "circular")])
def test_confirm_refused_not_a_legal_text(label, rank):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], label=label, rank=rank)
    refused("not_a_legal_text", RID, text_id, version, "Personne Inventee", cat=cat)


def test_list_rule_states_covers_every_rule():
    cat = real_catalogue()
    states = list_rule_states(cat)
    ids = [s.rule_id for s in states]
    deadline_ids = [d["id"] for d in cat.data["deadlines"]]
    assert cat.committee_routing == []
    assert ids == deadline_ids + ["article_50_thresholds", "late_penalty"]
    by_id = {s.rule_id: s for s in states}
    assert not [s.rule_id for s in states if s.kind == "legal" and s.status == "active"]
    assert by_id["offer_validity_j120"].status == "active"
    for s in states:
        if s.kind == "legal":
            assert s.missing, s.rule_id


def test_list_rule_states_does_not_raise_on_a_bad_rule(monkeypatch):
    cat = real_catalogue()
    real = citations.citation_state

    def flaky(rule_id, c=None):
        if rule_id == "payment_order":
            raise RuntimeError("bad rule")
        return real(rule_id, c)

    monkeypatch.setattr(confirm, "citation_state", flaky)
    ids = [s.rule_id for s in list_rule_states(cat)]
    assert "payment_order" not in ids and "late_penalty" in ids and "offer_validity_j120" in ids


def test_list_rule_states_reports_what_is_missing_and_never_raises_on_a_broken_catalogue():
    cat = own_catalogue()
    [state] = list_rule_states(cat)
    assert state.status == "to_confirm" and state.missing == ["not_confirmed"]
    text_id, version = invented_corpus(["53"])
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert list_rule_states(cat)[0].status == "active"
    pending = list_rule_states(own_catalogue(days="to_confirm"))[0]  # the row read another value: outdated
    assert pending.status == "to_confirm" and pending.missing == ["pending_fields", "confirmation_outdated"]
    assert list_rule_states(type(cat)({"deadlines": [{"id": "a", "kind": "legal"}, {"id": "a", "kind": "legal"}]})) == []


def test_confirm_rule_is_called_only_from_the_cli():
    allowed = {PLATFORM / "modules/proc_rules/confirm.py", PLATFORM / "app/cli.py"}
    offenders = []
    for path in PLATFORM.rglob("*.py"):
        rel = path.relative_to(PLATFORM)
        if any(p in ("tests", ".venv", "node_modules", "__pycache__") for p in rel.parts) or path in allowed:
            continue
        if "confirm_rule(" in path.read_text(encoding="utf-8", errors="ignore"):
            offenders.append(str(rel))
    assert offenders == []
