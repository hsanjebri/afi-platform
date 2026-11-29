"""Every recorded entry writes one audit entry; a failed write is closed by the repair pass (#56)."""
import json

import pytest

from modules.audit import contract as audit
from modules.audit.contract import requires_validation
from modules.proc_contracts import service
from modules.proc_contracts.tests.record_helpers import (
    LOT, bid, order, record, repo_with, signed_lot, statement,
)


def entries():
    return sorted((e for e in audit.list_events(module="proc_contracts", limit=1000)
                   if e.action == "proc_contracts.entry_recorded"), key=lambda e: int(e.id))


def test_one_audit_entry_per_recorded_fact():
    repo = repo_with(signed_lot())
    first = record(repo, order(on=-90))
    second = record(repo, statement(on=-60, amount="1234.567"))
    got = entries()
    assert [e.dedupe_key for e in got] == [f"proc_contracts.entry_recorded:{first.id}",
                                           f"proc_contracts.entry_recorded:{second.id}"]
    e = got[1]
    assert (e.actor, e.actor_kind, e.target) == ("agent-test", "user", f"lot:{LOT}")
    assert e.validation.decision == "confirmed" and e.validation.by == "agent-test"
    assert e.details["kind"] == "payment_statement" and e.details["phase"] == "payment_statements"
    assert {s.ref for s in e.sources} == {f"entry:{second.id}", f"lot:{LOT}"}


def test_the_action_is_not_a_bf18_verb():
    record(repo_with(signed_lot()), order(on=-90))
    (e,) = entries()
    assert e.action == "proc_contracts.entry_recorded" and not requires_validation(e.action)


def test_no_amount_bidder_note_or_name_reaches_the_audit_trail():
    repo = repo_with(signed_lot())
    record(repo, bid(bidder="Entreprise Secrète", amount="98765.432", note="remarque interne"))
    record(repo, statement(on=-60, amount="4321.123", note="remarque interne"))
    blob = json.dumps([e.model_dump(mode="json") for e in entries()], ensure_ascii=False)
    for secret in ("Entreprise Secrète", "98765.432", "4321.123", "remarque interne"):
        assert secret not in blob
    assert all(e.details["has_note"] for e in entries())


def test_correction_is_audited_with_its_target():
    repo = repo_with(signed_lot())
    first = record(repo, statement(on=-60))
    fixed = record(repo, statement(on=-60, correction=True, corrects=first.id, note="erreur de saisie"))
    last = entries()[-1]
    assert last.details["correction"] is True and last.details["corrects"] == first.id
    assert last.dedupe_key.endswith(f":{fixed.id}")


def test_failed_audit_write_is_closed_by_the_repair_pass(monkeypatch):
    repo = repo_with(signed_lot())
    real = audit.record

    def boom(event):
        raise RuntimeError("boom")
    monkeypatch.setattr(audit, "record", boom)
    with pytest.raises(audit.AuditWriteFailed):
        record(repo, order(on=-90))
    monkeypatch.setattr(audit, "record", real)
    assert len(repo.list_entries()) == 1 and entries() == []        # the fact is kept, the audit row is missing
    assert service.repair_audit_trail(repo).written == 1
    assert len(entries()) == 1
    assert service.repair_audit_trail(repo).written == 0                    # idempotent


def test_repair_for_other_ids_leaves_entries_alone():
    repo = repo_with(signed_lot())
    saved = record(repo, order(on=-90))
    assert service.repair_audit_trail(repo, alert_ids=[], event_ids=[], location_ids=[], plan_link_ids=[],
                                      entry_ids=[saved.id + 99]).written == 0
