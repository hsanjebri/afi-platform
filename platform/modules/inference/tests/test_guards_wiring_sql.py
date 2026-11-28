"""The real guards store behind the inference pipeline, on a temporary migrated database.

Guards builds its store lazily from the configured database URL and keeps it for the life of the process,
and inference tests may reach guards only through its contract (no SQL on its tables from here). So each
scenario runs in a child Python process whose `DATABASE_URL` is the temporary database (or a closed port):
the child builds the production `ContractGuards()` over a fake `lunaroute` server, and prints one JSON line
with the outcome and the egress entries that `modules.guards.contract.list_egress` returns (never a payload).
The column-level check of the egress table itself lives in guards' own tests (`test_guards_sql.py`,
`test_egress_log_columns` and `test_markers_only_in_mapping_columns`). Fake markers only.

Budgets: a scenario on the real store gets a call time of 30 s, an attempt time of 20 s, a read time of 5 s and
a guards timeout of 10 s (a loaded machine must not turn a slow database into a refusal), and a hard limit
of 240 s per child. The dead-database scenarios keep the fast defaults (call 1.5 s, guards 2 s, limit 90 s).
"""
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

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

from modules.inference.contract import (
    DecideRequest,
    EmbedRequest,
    GenerateRequest,
    PolicyBlocked,
    decide,
    embed,
    generate,
)
from modules.inference.protection import ContractGuards
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.tests.fake_http_server import FakeHTTPServer
from modules.inference.tests.helpers import write_registry
from modules.inference.tests.openai_fixtures import build_runtime, openai_handler, standard_models

args = json.loads(sys.argv[1])
from modules.guards.contract import list_egress


def task(name, model, fallbacks=(), pseudonymise=False, operation="generate", priority="live"):
    return {"task": name, "operation": operation, "priority": priority, "model": model,
            "fallbacks": list(fallbacks), "pseudonymise": pseudonymise}


tasks = [
    task("proc.leak_sql", "lunaroute.chat"),
    task("proc.leak_sql_pseudo", "lunaroute.chat", pseudonymise=True),
    task("proc.leak_sql_fallback", "lunaroute.chat", ["ollama.chat"]),
    task("proc.leak_sql_local", "ollama.chat"),
    task("proc.leak_sql_pick_pseudo", "lunaroute.chat", pseudonymise=True, operation="decide"),
    task("proc.leak_sql_emb_pseudo", "lunaroute.embed", pseudonymise=True, operation="embed",
         priority="background"),
]
with tempfile.TemporaryDirectory() as tmp, \
        FakeHTTPServer(openai_handler({"*": args["luna"]})) as luna, \
        FakeHTTPServer(openai_handler({"*": "reply:local-reply"})) as ollama:
    registry = write_registry(Path(tmp), standard_models(), tasks)
    rt = build_runtime(registry, {"lunaroute": luna, "ollama": ollama}, guards=ContractGuards(),
                       budgets=args["budgets"])
    result = {}
    try:
        with use_runtime(rt):
            try:
                messages = [{"role": "user", "content": args["content"], "level": "internal"}]
                if args["operation"] == "decide":
                    reply = decide(DecideRequest(task=args["task"], messages=messages, options_level="internal",
                                                 options=["alpha-option", "Choisir " + args["content"]]))
                    result["outcome"], result["text"] = "ok", reply.choice
                elif args["operation"] == "embed":
                    reply = embed(EmbedRequest(task=args["task"], level="internal",
                                               texts=["premier texte", args["content"]]))
                    result["outcome"], result["text"] = "ok", str(len(reply.vectors))
                else:
                    reply = generate(GenerateRequest(task=args["task"], messages=messages))
                    result["outcome"], result["text"] = "ok", reply.text
            except PolicyBlocked:
                result["outcome"] = "blocked"
            except Exception as exc:
                result["outcome"] = type(exc).__name__
    finally:
        shutdown(rt)
    result["luna_bodies"] = [r.body.decode("utf-8", "replace") for r in luna.requests]
    result["ollama_count"] = len(ollama.requests)
    try:
        result["egress"] = [e.model_dump(mode="json") for e in list_egress(limit=100)] if args["egress"] else None
    except Exception as exc:
        result["egress"] = "unavailable: " + type(exc).__name__
print("RESULT " + json.dumps(result))
'''


REAL_STORE_BUDGETS = {"call_s": 30.0, "attempt_s": 20.0, "read_s": 5.0}


def run_child(database_url: str, task: str, content: str, luna: str = "ok", real_store: bool = True,
              operation: str = "generate") -> dict:
    env = {**os.environ, "DATABASE_URL": database_url}
    if real_store:
        env["INFERENCE_GUARDS_TIMEOUT_S"] = "10"
    args = {"task": task, "content": content, "luna": luna, "egress": real_store, "operation": operation,
            "budgets": REAL_STORE_BUDGETS if real_store else {}}
    proc = subprocess.run(
        [sys.executable, "-c", CHILD, json.dumps(args)],
        cwd=PLATFORM_DIR, env=env, capture_output=True, text=True, timeout=240 if real_store else 90)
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
            yield url
        finally:
            engine.dispose()


def egress_entries(result: dict, task: str) -> list[dict]:
    """The egress entries the contract listed in the child, for one task."""
    assert isinstance(result["egress"], list), result["egress"]
    return [e for e in result["egress"] if e["task"] == task]


def test_done_when_one_record_for_a_call_that_left(migrated):
    url = migrated
    result = run_child(url, "proc.leak_sql", f"dossier {CIN} suivi par M. {PERSON} Alpha")
    assert result["outcome"] == "ok" and len(result["luna_bodies"]) == 1
    body = result["luna_bodies"][0]
    assert CIN not in body and PERSON not in body and "[CIN]" in body
    rows = egress_entries(result, "proc.leak_sql")
    assert len(rows) == 1
    row = rows[0]
    assert row["provider"] == "lunaroute" and row["level"] == "internal"
    assert row["replaced"] >= 1 and row["blocked"] is False
    assert len(row["payload_digest"]) == 64 and row["mapping_id"] is None


def test_pseudonymised_call_restores_through_the_real_store(migrated):
    url = migrated
    result = run_child(url, "proc.leak_sql_pseudo", f"le montant est {AMOUNT} pour le lot", luna=LUNA_REPLY)
    assert result["outcome"] == "ok" and len(result["luna_bodies"]) == 1
    assert "9999" not in result["luna_bodies"][0] and "[AMOUNT_A]" in result["luna_bodies"][0]
    assert result["text"] == f"valeur {AMOUNT} confirmee"  # the caller gets the restored reply
    # the provider got a placeholder, the caller the restored reply: the mapping went through the real store
    rows = egress_entries(result, "proc.leak_sql_pseudo")
    assert len(rows) == 1 and rows[0]["mapping_id"] is not None and rows[0]["replaced"] >= 1
    assert rows[0]["level"] == "internal"


def test_pseudonymised_decide_sends_placeholders_through_the_real_store(migrated):
    url = migrated
    result = run_child(url, "proc.leak_sql_pick_pseudo", f"le montant est {AMOUNT} pour le lot", operation="decide")
    assert result["outcome"] == "ok" and len(result["luna_bodies"]) == 1
    body = result["luna_bodies"][0]
    assert "9999" not in body and "[AMOUNT_A]" in body
    assert result["text"] in ("alpha-option", f"Choisir le montant est {AMOUNT} pour le lot")  # an original option
    rows = egress_entries(result, "proc.leak_sql_pick_pseudo")
    assert len(rows) == 1 and rows[0]["mapping_id"] is not None and rows[0]["replaced"] >= 1
    assert rows[0]["provider"] == "lunaroute" and rows[0]["blocked"] is False


def test_pseudonymised_embed_sends_placeholders_through_the_real_store(migrated):
    url = migrated
    result = run_child(url, "proc.leak_sql_emb_pseudo", f"le montant est {AMOUNT} pour le lot", operation="embed")
    assert result["outcome"] == "ok" and result["text"] == "2" and len(result["luna_bodies"]) == 1
    body = result["luna_bodies"][0]
    assert "9999" not in body and "[AMOUNT_A]" in body
    rows = egress_entries(result, "proc.leak_sql_emb_pseudo")
    assert len(rows) == 1 and rows[0]["mapping_id"] is not None and rows[0]["replaced"] >= 1
    assert rows[0]["provider"] == "lunaroute" and rows[0]["blocked"] is False


def test_refused_call_leaves_no_record(migrated):
    url = migrated
    result = run_child(url, "proc.leak_sql", f"le montant est {AMOUNT}")
    assert result["outcome"] == "blocked" and result["luna_bodies"] == []
    assert egress_entries(result, "proc.leak_sql") == []


def test_local_model_leaves_no_record(migrated):
    url = migrated
    result = run_child(url, "proc.leak_sql_local", f"dossier {CIN} et {AMOUNT}")
    assert result["outcome"] == "ok" and result["text"] == "local-reply"
    assert result["luna_bodies"] == [] and result["ollama_count"] == 1
    assert egress_entries(result, "proc.leak_sql_local") == []


def test_egress_rows_hold_no_marker(migrated):
    url = migrated
    content = f"dossier {CIN} suivi par M. {PERSON} Alpha, voir {AMOUNT}"
    run_child(url, "proc.leak_sql", content)  # refused: the amount
    run_child(url, "proc.leak_sql", f"dossier {CIN} suivi par M. {PERSON} Alpha")  # sent
    last = run_child(url, "proc.leak_sql_pseudo", content, luna=LUNA_REPLY)  # sent, pseudonymised
    rows = last["egress"]  # the contract's listing, read after the three calls
    assert isinstance(rows, list) and len(rows) == 2
    for row in rows:
        for field, value in row.items():
            # a sha256 hex digest carries no text, and a 4-digit marker turns up in a random one ~1.5 % of the time
            if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value):
                continue
            # a generated ISO timestamp carries no text, and its microseconds can hold 9999 (main, 2026-11-28)
            if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)?", value):
                continue
            rendered = json.dumps(value)
            for marker in (CIN, PERSON, "Alpha", "9999", "dossier", "montant"):
                assert marker not in rendered, f"marker in field {field}"


def test_unreachable_guards_database_sends_nothing_external_and_local_still_serves():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed_port = s.getsockname()[1]
    dead_url = f"postgresql+psycopg://afi:afi_local@127.0.0.1:{closed_port}/afi"
    ext = run_child(dead_url, "proc.leak_sql", f"dossier {CIN}", real_store=False)
    assert ext["luna_bodies"] == [] and ext["outcome"] != "ok"
    fallback = run_child(dead_url, "proc.leak_sql_fallback", f"dossier {CIN}", real_store=False)
    assert fallback["luna_bodies"] == []  # the external call was not sent
    assert fallback["outcome"] == "ok" and fallback["text"] == "local-reply" and fallback["ollama_count"] == 1
    local = run_child(dead_url, "proc.leak_sql_local", f"dossier {CIN}", real_store=False)
    assert local["outcome"] == "ok" and local["text"] == "local-reply"
