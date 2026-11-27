"""The leak flow against PostgreSQL, on the production engine settings. Every value is invented."""
import logging
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.guards import contract, service
from modules.guards.contract import (
    EgressRecord,
    GuardsUnavailable,
    OutboundScanRequest,
    PseudonymiseRequest,
)
from modules.guards.store import SqlStore, make_engine

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
BIDDER = "Societe Fictive Omega"
DOC_ID = "DOC-FAKE-ZETA"
NAME = "Fakename Alpha"
AMOUNT = "9999 DT"
SCOPE = "scope-fake"
WRITTEN = [BIDDER, DOC_ID, NAME, AMOUNT]
# what a name key looks like (letters and digits only, lower case): allowed in value_key only
KEYS = [BIDDER.replace(" ", "").lower(), NAME.replace(" ", "").lower()]
EGRESS_COLUMNS = {"id", "at", "task", "provider", "model", "level", "mapping_id", "findings", "replaced",
                  "blocked", "payload_digest"}


@pytest.fixture
def migrated_url():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            yield url
        finally:
            engine.dispose()


@pytest.fixture
def sql(migrated_url):
    engine = make_engine(migrated_url)
    sql_store = SqlStore(engine)
    service.use_store(sql_store)
    try:
        yield sql_store
    finally:
        service.reset_store()
        engine.dispose()


def _record(**kw):
    base = dict(at=NOW, task="proc.legal_qa", provider="ollama", model="llama3.1:8b", level="confidential",
                blocked=True, payload_digest="a" * 64)
    return EgressRecord(**{**base, **kw})


def _flow():
    """The documented order on a text that holds every kind of marker."""
    original = f"{BIDDER} a remis {DOC_ID} pour {AMOUNT}; contact {NAME}."
    issued = contract.pseudonymise(PseudonymiseRequest(
        text=original, scope=SCOPE, known_bidders=[BIDDER], known_persons=[NAME], known_references=[DOC_ID]))
    scan = contract.scan_outbound(OutboundScanRequest(
        text=original, task="proc.legal_qa", model="llama3.1:8b", clearance="internal", level="internal",
        known_bidders=[BIDDER], known_names=[NAME], confidential_document_ids=[DOC_ID]))
    digest = contract.payload_digest(issued.text)
    recorded = contract.record_egress(_record(
        level=scan.level, blocked=not scan.allowed, mapping_id=issued.mapping_id,
        findings=sorted({f.kind for f in scan.findings}), replaced=len(issued.pseudonyms),
        payload_digest=digest))
    return original, issued, scan, digest, recorded


def test_done_when_against_postgres(sql):
    original, issued, scan, digest, recorded = _flow()
    assert scan.allowed is False and "level_above_clearance" in scan.reasons
    for written in WRITTEN:
        assert written not in issued.text
    assert contract.restore(issued.text, issued) == original
    listed = contract.list_egress()
    assert [r.id for r in listed] == [recorded.id]
    assert listed[0].payload_digest == digest and listed[0].blocked is True
    assert listed[0].mapping_id == issued.mapping_id
    # the same scope gives the same placeholders on a second call
    again = contract.pseudonymise(PseudonymiseRequest(text=f"{BIDDER} encore", scope=SCOPE, known_bidders=[BIDDER]))
    assert again.mapping_id == issued.mapping_id
    assert again.pseudonyms[0].placeholder in issued.text


def test_egress_log_columns(sql):
    _flow()
    with sql._engine.connect() as conn:
        columns = {r.column_name for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'guards' AND table_name = 'egress_log'"))}
    assert columns == EGRESS_COLUMNS


def test_markers_only_in_mapping_columns(sql):
    _flow()
    allowed = {("pseudonym_issue_entries", "original"), ("pseudonym_entries", "value_key")}
    needles = WRITTEN + KEYS
    seen_in_allowed = set()
    with sql._engine.connect() as conn:
        columns = conn.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'guards' ORDER BY table_name, ordinal_position")).all()
        assert {t for t, _ in columns} >= {
            "pseudonym_scopes", "pseudonym_entries", "pseudonym_issues", "pseudonym_issue_entries",
            "egress_log", "digest_key"}
        for table, column in columns:
            for needle in needles:
                hit = conn.execute(text(
                    f'SELECT count(*) FROM guards."{table}" '
                    f'WHERE position(lower(:n) in lower(CAST("{column}" AS text))) > 0'),
                    {"n": needle}).scalar_one()
                if (table, column) in allowed:
                    if hit:
                        seen_in_allowed.add((table, column))
                else:
                    assert hit == 0, (table, column)
    assert seen_in_allowed == allowed


def test_no_original_in_sqlalchemy_logs(migrated_url, caplog):
    for level in (logging.INFO, logging.DEBUG):
        caplog.clear()
        for name in ("", "afi", "sqlalchemy.engine"):
            caplog.set_level(level, logger=name)
        engine = make_engine(migrated_url)  # built after the level is set: its connections log
        service.use_store(SqlStore(engine))
        try:
            original, issued, _, _, _ = _flow()
            contract.restore(issued.text, issued)
            # a unique violation: the same scope inserted twice, the key value inside the server message
            with pytest.raises(GuardsUnavailable) as caught:
                service.store()._run(lambda conn: [conn.execute(
                    text("INSERT INTO guards.pseudonym_scopes (mapping_id, scope) VALUES (gen_random_uuid(), :s)"),
                    {"s": SCOPE}) for _ in range(2)])
            assert caught.value.__cause__ is None and SCOPE not in str(caught.value)
            sqlalchemy_records = [r for r in caplog.records if r.name.startswith("sqlalchemy.engine")]
            assert sqlalchemy_records, f"no SQLAlchemy record at level {level}: the test would pass for nothing"
            assert any("INSERT INTO guards" in r.getMessage() for r in sqlalchemy_records)
            for needle in (*WRITTEN, SCOPE, *KEYS):
                assert needle not in caplog.text, (level, needle)
        finally:
            service.reset_store()
            engine.dispose()


def test_health_ok_after_migration(sql):
    health = contract.health()
    assert health.status == "ok" and health.module == "guards"
