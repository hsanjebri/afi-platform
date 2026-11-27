"""`rassed audit`: one line per entry, empty message, refused limit."""
from datetime import UTC, datetime

from app.cli import main
from modules.audit.contract import AuditEvent, record

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def seed(key, **over):
    data = dict(dedupe_key=key, at=NOW, actor="system", actor_kind="system", module="proc_contracts",
                action="proc_contracts.alert_raised", target="tender:1")
    data.update(over)
    return record(AuditEvent(**data))


def test_cli_audit_lists_lines_and_empty_message(capsys):
    assert main(["audit"]) == 0
    assert capsys.readouterr().out.strip() == "Aucune entrée d'audit."
    first = seed("a")
    second = seed("b", target="tender:2")
    assert main(["audit"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith(f"#{second.id} 2026-11-27 09:00 UTC · system:system · ")
    assert lines[1].startswith(f"#{first.id} ")
    assert main(["audit", "--target", "tender:1", "--lang", "ar"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "دون مصادقة بشرية" in out[0]


def test_cli_audit_refuses_bad_limit(capsys):
    assert main(["audit", "--limit", "0"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("Refusé :") and captured.out == ""
