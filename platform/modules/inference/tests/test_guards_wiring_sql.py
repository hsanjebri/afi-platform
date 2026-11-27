"""The real guards store behind the inference pipeline, on a temporary migrated database.

Guards builds its store lazily from the configured database URL and keeps it for the life of the process,
and inference tests may reach guards only through its contract. So each scenario runs in a child Python
process whose `DATABASE_URL` is the temporary database (or a closed port): the child builds the production
`ContractGuards()` over a fake `lunaroute` server and prints one JSON line; this test then reads the
database with plain SQL. Fake markers only.
"""
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from kernel.db import db_available
from kernel.migrations import upgrade
from kernel.testing import guarded_engine, temporary_database

pytestmark = pytest.mark.integration

PLATFORM_DIR = Path(__file__).resolve().parents[3]
CIN = "00000000"
PERSON = "Fakename"
AMOUNT = "9999 DT"
LUNA_REPLY = "reply:valeur [AMOUNT_A] confirmee"

CHILD = r'''
import json, sys, tempfile
from pathlib import Path

from modules.inference.contract import GenerateRequest, PolicyBlocked, generate
from modules.inference.protection import ContractGuards
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.tests.fake_http_server import FakeHTTPServer
from modules.inference.tests.helpers import write_registry
from modules.inference.tests.openai_fixtures import build_runtime, openai_handler, standard_models

args = json.loads(sys.argv[1])


def task(name, model, fallbacks=(), pseudonymise=False):
    return {"task": name, "operation": "generate", "priority": "live", "model": model,
            "fallbacks": list(fallbacks), "pseudonymise": pseudonymise}


tasks = [
    task("proc.leak_sql", "lunaroute.chat"),
    task("proc.leak_sql_pseudo", "lunaroute.chat", pseudonymise=True),
    task("proc.leak_sql_fallback", "lunaroute.chat", ["ollama.chat"]),
    task("proc.leak_sql_local", "ollama.chat"),
]
with tempfile.TemporaryDirectory() as tmp, \
        FakeHTTPServer(openai_handler({"*": args["luna"]})) as luna, \
        FakeHTTPServer(openai_handler({"*": "reply:local-reply"})) as ollama:
    registry = write_registry(Path(tmp), standard_models(), tasks)
    rt = build_runtime(registry, {"lunaroute": luna, "ollama": ollama}, guards=ContractGuards())
    result = {}
    try:
        with use_runtime(rt):
            try:
                reply = generate(GenerateRequest(task=args["task"], messages=[
                    {"role": "user", "content": args["content"], "level": "internal"}]))
                result["outcome"], result["text"] = "ok", reply.text
            except PolicyBlocked:
                result["outcome"] = "blocked"
            except Exception as exc:
                result["outcome"] = type(exc).__name__
    finally:
        shutdown(rt)
    result["luna_bodies"] = [r.body.decode("utf-8", "replace") for r in luna.requests]
    result["ollama_count"] = len(ollama.requests)
print("RESULT " + json.dumps(result))
'''


def run_child(database_url: str, task: str, content: str, luna: str = "ok") -> dict:
    env = {**os.environ, "DATABASE_URL": database_url}
    proc = subprocess.run(
        [sys.executable, "-c", CHILD, json.dumps({"task": task, "content": content, "luna": luna})],
        cwd=PLATFORM_DIR, env=env, capture_output=True, text=True, timeout=90)
    lines = [line for line in proc.stdout.splitlines() if line.startswith("RESULT ")]
    assert proc.returncode == 0 and lines, f"child failed rc={proc.returncode}: {proc.stderr[-1500:]}"
    return json.loads(lines[-1][len("RESULT "):])


@pytest.fixture
def migrated():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            yield url, engine
        finally:
            engine.dispose()


def egress_rows(engine, task: str) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT * FROM guards.egress_log WHERE task = :task"), {"task": task}).mappings().all()
    return [dict(r) for r in rows]


def count(engine, table: str) -> int:
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM guards.{table}")).scalar_one()


def test_done_when_one_record_for_a_call_that_left(migrated):
    url, engine = migrated
    result = run_child(url, "proc.leak_sql", f"dossier {CIN} suivi par M. {PERSON} Alpha")
    assert result["outcome"] == "ok" and len(result["luna_bodies"]) == 1
    body = result["luna_bodies"][0]
    assert CIN not in body and PERSON not in body and "[CIN]" in body
    rows = egress_rows(engine, "proc.leak_sql")
    assert len(rows) == 1
    row = rows[0]
    assert row["provider"] == "lunaroute" and row["level"] == "internal"
    assert row["replaced"] >= 1 and row["blocked"] is False
    assert len(row["payload_digest"]) == 64 and row["mapping_id"] is None


def test_pseudonymised_call_restores_through_the_real_store(migrated):
    url, engine = migrated
    result = run_child(url, "proc.leak_sql_pseudo", f"le montant est {AMOUNT} pour le lot", luna=LUNA_REPLY)
    assert result["outcome"] == "ok" and len(result["luna_bodies"]) == 1
    assert "9999" not in result["luna_bodies"][0] and "[AMOUNT_A]" in result["luna_bodies"][0]
    assert result["text"] == f"valeur {AMOUNT} confirmee"  # the caller gets the restored reply
    assert count(engine, "pseudonym_issue_entries") >= 1  # the mapping lives in guards' tables
    rows = egress_rows(engine, "proc.leak_sql_pseudo")
    assert len(rows) == 1 and rows[0]["mapping_id"] is not None and rows[0]["replaced"] >= 1
    assert rows[0]["level"] == "internal"


def test_refused_call_leaves_no_record(migrated):
    url, engine = migrated
    result = run_child(url, "proc.leak_sql", f"le montant est {AMOUNT}")
    assert result["outcome"] == "blocked" and result["luna_bodies"] == []
    assert egress_rows(engine, "proc.leak_sql") == []


def test_local_model_leaves_no_record(migrated):
    url, engine = migrated
    result = run_child(url, "proc.leak_sql_local", f"dossier {CIN} et {AMOUNT}")
    assert result["outcome"] == "ok" and result["text"] == "local-reply"
    assert result["luna_bodies"] == [] and result["ollama_count"] == 1
    assert egress_rows(engine, "proc.leak_sql_local") == []


def test_egress_rows_hold_no_marker(migrated):
    url, engine = migrated
    content = f"dossier {CIN} suivi par M. {PERSON} Alpha, voir {AMOUNT}"
    run_child(url, "proc.leak_sql", content)  # refused: the amount
    run_child(url, "proc.leak_sql", f"dossier {CIN} suivi par M. {PERSON} Alpha")  # sent
    run_child(url, "proc.leak_sql_pseudo", content, luna=LUNA_REPLY)  # sent, pseudonymised
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT * FROM guards.egress_log")).mappings().all()
    assert len(rows) == 2
    for row in rows:
        for column, value in row.items():
            rendered = str(value)
            for marker in (CIN, PERSON, "Alpha", "9999", "dossier", "montant"):
                assert marker not in rendered, f"marker in column {column}"


def test_unreachable_guards_database_sends_nothing_external_and_local_still_serves():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed_port = s.getsockname()[1]
    dead_url = f"postgresql+psycopg://afi:afi_local@127.0.0.1:{closed_port}/afi"
    ext = run_child(dead_url, "proc.leak_sql", f"dossier {CIN}")
    assert ext["luna_bodies"] == [] and ext["outcome"] != "ok"
    fallback = run_child(dead_url, "proc.leak_sql_fallback", f"dossier {CIN}")
    assert fallback["luna_bodies"] == []  # the external call was not sent
    assert fallback["outcome"] == "ok" and fallback["text"] == "local-reply" and fallback["ollama_count"] == 1
    local = run_child(dead_url, "proc.leak_sql_local", f"dossier {CIN}")
    assert local["outcome"] == "ok" and local["text"] == "local-reply"
