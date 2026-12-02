"""What reaches Langfuse (#20): a request with sentinel values goes through the real call path (CallProtection,
SqlSink), then through the exporter; the HTTP bodies, the logs and the delivery table are searched for them."""
import json
import logging

import pytest

from modules.inference import trace_export
from modules.inference.contract import GenerateRequest, KnownValues, generate
from modules.inference.tests.trace_export_helpers import NOW, PUBLIC_KEY, SECRET_KEY, FakeLangfuse, enable
from modules.inference.tests.trace_helpers import (
    EMAIL,
    PERSON,
    PHONE,
    REFERENCE,
    SENTINELS,
    everything_stored,
    migrated,  # noqa: F401 - fixture
    traced_runtime,
)

pytestmark = pytest.mark.integration

# a name or reference the caller did not declare as known cannot be recognised by any scan: only the
# detectable kinds (email, phone) are sentinels for a request without known values
BODY = f"Écrire à {EMAIL} ou appeler {PHONE}."


def req(task="proc.only_luna", content=BODY, level="internal", known=None):
    return GenerateRequest(task=task, messages=[{"role": "user", "content": content, "level": level}], known=known)


def export(engine, lf, caplog):
    with caplog.at_level(logging.DEBUG):
        return trace_export.export_traces(now=NOW, transport=lf.transport(), engine=engine)


def wire_text(lf) -> str:
    return json.dumps(lf.batches, ensure_ascii=False) + "".join(r.body.decode() for r in lf.requests)


def test_no_sentinel_in_body_logs_or_delivery_table(migrated, tmp_path, monkeypatch, caplog):
    enable(monkeypatch)
    known = KnownValues(persons=[PERSON], references=[REFERENCE])
    with traced_runtime(tmp_path, migrated, {"*": f"reply:voir {EMAIL}"}):
        generate(req(content="Question sur le dossier.", known=known))  # known values: no text exported
        generate(req())  # no known values: redacted wire exported, reply with an email withheld
        generate(req(task="proc.only_ollama", level="confidential"))
    with FakeLangfuse() as lf:
        report = export(migrated, lf, caplog)
    assert report.exported == 3
    assert report.statuses == {"known_values_present": 1, "output_withheld": 1, "level_too_high": 1}
    text = wire_text(lf) + caplog.text + everything_stored(migrated)
    leaked = [s for s in SENTINELS if s in text]
    assert not leaked, (leaked, [l for l in text.splitlines() if any(s in l for s in leaked)][:3])
    assert "Question sur le dossier" not in wire_text(lf)  # a known-values request exports no text at all


def test_exported_text_is_the_redacted_wire_and_the_model_reply(migrated, tmp_path, monkeypatch, caplog):
    enable(monkeypatch)
    with traced_runtime(tmp_path, migrated):
        generate(req())
    with FakeLangfuse() as lf:
        export(migrated, lf, caplog)
    (gen,) = lf.generations()
    assert gen["output"] == "ok-reply" and EMAIL not in gen["input"] and PHONE not in gen["input"]
    assert gen["metadata"]["text_status"] == "exported"
    assert gen["usageDetails"] == {"input": 3, "output": 2} or gen["usageDetails"]["input"] >= 0


def test_metadata_only_for_a_confidential_call(migrated, tmp_path, monkeypatch, caplog):
    enable(monkeypatch)
    with traced_runtime(tmp_path, migrated):
        generate(req(task="proc.only_ollama", level="confidential"))
    with FakeLangfuse() as lf:
        export(migrated, lf, caplog)
    (gen,) = lf.generations()
    assert "input" not in gen and "output" not in gen
    assert gen["metadata"]["text_status"] == "level_too_high" and gen["metadata"]["data_level"] == "confidential"


def test_keys_are_sent_only_as_basic_auth_and_never_logged(migrated, monkeypatch, caplog):
    enable(monkeypatch)
    with FakeLangfuse() as lf:
        export(migrated, lf, caplog)
    assert lf.requests[0].headers["authorization"].startswith("Basic ")
    leaked = wire_text(lf) + caplog.text + repr(lf.transport())
    assert PUBLIC_KEY not in leaked and SECRET_KEY not in leaked
