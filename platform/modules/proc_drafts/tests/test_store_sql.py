"""proc_drafts on PostgreSQL: migration vs adapter tables (drift guard), round trips, the one-pending rule and
concurrent changes, each on a migrated temporary database through a guarded engine."""
import re
import threading
from datetime import UTC, datetime

import pytest
from sqlalchemy import CheckConstraint, Engine, Table, inspect, text
from sqlalchemy.dialects import postgresql

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.audit import contract as audit
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import service
from modules.proc_drafts.adapters import sql
from modules.proc_drafts.adapters.sql import SqlDraftStore
from modules.proc_drafts.contract import DRAFT_KINDS, REQUIRED_FIELDS, SCHEMA, Actor, DraftCalculation, DraftRejected
from modules.proc_drafts.tests.test_service import reminder_fields
from modules.proc_rules import contract as rules

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
OFFICER = Actor(id="u-officer", name="Responsable achats")


def _type(column_type) -> str:
    return str(column_type.compile(dialect=postgresql.dialect()))


def table_differences(engine: Engine, table: Table) -> list[str]:
    """Column names, types, nullability, primary key and indexed columns (the proc_contracts drift guard's scope)."""
    insp = inspect(engine)
    if not insp.has_table(table.name, schema=table.schema):
        return [f"{table.name}: missing in database"]
    out = []
    reflected = {c["name"]: c for c in insp.get_columns(table.name, schema=table.schema)}
    declared = {c.name: c for c in table.columns}
    out += [f"{table.name}.{n}: one side only" for n in sorted(reflected.keys() ^ declared.keys())]
    for name in sorted(reflected.keys() & declared.keys()):
        if _type(reflected[name]["type"]) != _type(declared[name].type):
            out.append(f"{table.name}.{name}: type differs")
        if reflected[name]["nullable"] != declared[name].nullable:
            out.append(f"{table.name}.{name}: nullability differs")
    pk = insp.get_pk_constraint(table.name, schema=table.schema)["constrained_columns"]
    if set(pk) != {c.name for c in table.primary_key.columns}:
        out.append(f"{table.name}: primary key differs")
    indexed = {tuple(i["column_names"]) for i in insp.get_indexes(table.name, schema=table.schema)}
    if indexed != {tuple(c.name for c in i.columns) for i in table.indexes}:
        out.append(f"{table.name}: indexed columns differ")
    return out


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def s(engine):
    return SqlDraftStore(engine)


def make(s, target="alert:1"):
    return service.create_draft("reminder_letter", target, "Relance AO 12", reminder_fields(), now=NOW, store=s,
                                calculation=DraftCalculation(name="offer_validity_j120", version="active"))


def test_migration_matches_adapter_tables(engine):
    for table in sql.metadata.tables.values():
        assert table_differences(engine, table) == []
    assert set(inspect(engine).get_table_names(schema=SCHEMA)) == {"alembic_version", "drafts", "draft_events"}


def test_round_trip_edit_and_decide(s):
    d = make(s)
    assert d.id is not None and d.created_at == NOW and d.calculation.name == "offer_validity_j120"
    e = service.edit_draft(d.id, {"extra_paragraph": "Merci."}, OFFICER, now=NOW, store=s)
    v = service.decide(e.id, "validated", OFFICER, note="ok", now=NOW, store=s)
    got = service.get_draft(d.id, store=s)
    assert got.draft == v and got.draft.fields["extra_paragraph"] == "Merci."
    assert [(h.action, h.version) for h in got.history] == [("created", 1), ("edited", 2), ("validated", 3)]
    assert service.health(store=s).details["drafts"] == 1   # "store" names the configured store


def test_one_pending_per_target_and_a_new_one_after_a_decision(s):
    first = make(s)
    assert make(s).id == first.id
    service.decide(first.id, "discarded", OFFICER, now=NOW, store=s)
    assert make(s).id != first.id
    assert [d.status for d in service.list_drafts(store=s)] == ["pending", "discarded"]


def test_concurrent_creations_give_one_draft(engine):
    ids, errors = [], []

    def worker():
        try:
            ids.append(make(SqlDraftStore(engine)).id)
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(set(ids)) == 1


def test_stale_change_is_refused(s):
    d = make(s)
    service.edit_draft(d.id, {"recipient": "A"}, OFFICER, now=NOW, store=s)
    stale = d.model_copy(update={"version": 2, "fields": {**d.fields, "recipient": "B"}})
    assert s.save_change(stale, 1, service.DraftEvent(at=NOW, action="edited", version=2)) is None
    service.decide(d.id, "validated", OFFICER, now=NOW, store=s)
    with pytest.raises(DraftRejected):
        service.edit_draft(d.id, {"recipient": "C"}, OFFICER, now=NOW, store=s)


def _quoted_kinds(sql_text: str) -> set[str]:
    return set(re.findall(r"'([a-z_]+)'", sql_text))


def test_kind_check_matches_draft_kinds(engine):
    with engine.connect() as conn:
        definition = conn.execute(text(
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
            "WHERE n.nspname = :schema AND c.conname = 'ck_drafts_kind'"), {"schema": SCHEMA}).scalar_one()
    assert _quoted_kinds(definition) == set(DRAFT_KINDS)
    declared = next(c for c in sql.drafts.constraints if isinstance(c, CheckConstraint) and c.name == "ck_drafts_kind")
    assert _quoted_kinds(str(declared.sqltext)) == set(DRAFT_KINDS)


def test_weekly_brief_kind_accepted_by_check(s):
    fields = {name: None for name in REQUIRED_FIELDS["weekly_brief"]} | {"observations": ""}
    draft = service.create_draft("weekly_brief", "weekly:2026-11-23:abc", "Note du lundi", fields, now=NOW, store=s)
    assert draft.kind == "weekly_brief"
    assert s.get(draft.id).kind == "weekly_brief"


def test_dalila_weekly_brief_kind_accepted_by_check(s):
    fields = {name: None for name in REQUIRED_FIELDS["dalila_weekly_brief"]} | {"observations": ""}
    draft = service.create_draft("dalila_weekly_brief", "dalila_weekly:2026-11-23:abc", "Note Dalila du lundi", fields,
                                 now=NOW, store=s)
    assert draft.kind == "dalila_weekly_brief"
    assert s.get(draft.id).kind == "dalila_weekly_brief"
    again = service.create_draft("dalila_weekly_brief", "dalila_weekly:2026-11-23:abc", "Note Dalila du lundi", fields,
                                 now=NOW, store=s)
    assert again.id == draft.id          # the one-pending rule is the idempotency of the Monday job


def test_commission_minutes_kind_accepted_by_check(s):
    fields = {name: None for name in REQUIRED_FIELDS["commission_minutes"]} | {"observations": ""}
    draft = service.create_draft("commission_minutes", "minutes:2026-11-20:1.1", "PV de commission", fields,
                                 now=NOW, store=s)
    assert draft.kind == "commission_minutes"
    assert s.get(draft.id).kind == "commission_minutes"


@pytest.mark.parametrize("kind", ["opening_checklist", "opening_minutes"])
def test_opening_kinds_round_trip(kind, s, monkeypatch):
    lots = [contracts.TenderLot(id=f"7.{i}", n=7, lot_index=i, lot=f"Lot fictif {i}", reference="REF-FICTIVE-X",
                                object="Objet fictif de test", nature="ordinary", opening=None, status="published")
            for i in (1, 2)]
    monkeypatch.setattr(contracts, "get_tender", lambda n: lots)
    monkeypatch.setattr(audit, "record", lambda event: event)
    monkeypatch.setattr(rules, "get_deadline", lambda rule_id, *a, **k: rules.DeadlineRule(
        id=rule_id, kind="legal", source="Art. 58", status="active", days=None))
    builder = {"opening_checklist": service.opening_checklist_from_tender,
               "opening_minutes": service.opening_minutes_from_tender}[kind]
    created = builder(7, now=NOW, store=s)
    assert created.kind == kind
    stored = s.get(created.id)
    assert stored == created
    assert stored.fields["opening"] is None
    assert [lot["id"] for lot in stored.fields["lots"]] == ["7.1", "7.2"]
    assert all(lot["opening"] is None for lot in stored.fields["lots"])


def test_preparation_kind_accepted_by_check_constraint(s, monkeypatch):
    """The migrated database holds a preparation checklist: the memory store alone would not catch ck_drafts_kind."""
    from modules.proc_drafts.tests.test_preparation_checklist import fields
    monkeypatch.setattr(audit, "record", lambda event: event)
    created = service.create_draft("preparation_checklist", "preparation:abc123", "Préparation : 50 ordinateurs",
                                   fields(), created_by="u-officer", now=NOW, store=s)
    stored = s.get(created.id)
    assert stored == created and stored.kind == "preparation_checklist" and stored.fields["estimated_ttc"] == "153456.789"
    assert [d.id for d in s.list(None, "preparation_checklist", None, 10)] == [created.id]
