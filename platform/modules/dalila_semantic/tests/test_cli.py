import json

import pytest

from modules.dalila_semantic import __main__ as cli
from modules.dalila_semantic import service
from modules.dalila_semantic.contract import SyncReport


def _report(status, reason=None):
    return SyncReport(status=status, version="a" * 64 if status != "no_ontology" else None, concepts=2,
                      documents=3, skipped=0, deleted=1, reason=reason)


@pytest.mark.parametrize("status,code", [("indexed", 0), ("up_to_date", 0), ("no_ontology", 1), ("busy", 1),
                                         ("failed", 1)])
def test_exit_codes(monkeypatch, capsys, status, code):
    monkeypatch.setattr(service, "sync_concepts", lambda force=False: _report(status, "x" if status == "failed" else None))
    assert cli.main(["sync"]) == code
    assert capsys.readouterr().out.strip()


def test_usage_error_is_two(capsys):
    assert cli.main([]) == 2
    assert cli.main(["sync", "--bogus"]) == 2
    assert cli.main(["other"]) == 2


def test_force_and_json(monkeypatch, capsys):
    seen = {}

    def fake(force=False):
        seen["force"] = force
        return _report("indexed")

    monkeypatch.setattr(service, "sync_concepts", fake)
    assert cli.main(["sync", "--force", "--json"]) == 0
    assert seen["force"] is True
    assert SyncReport.model_validate(json.loads(capsys.readouterr().out)).status == "indexed"
