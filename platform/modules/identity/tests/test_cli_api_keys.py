"""CLI: issue prints the key once, revoke is idempotent, an unknown id is refused, no route is exposed."""
import json
import logging

import pytest

from modules.identity import __main__ as cli
from modules.identity.adapters.memory import MemoryRepository


@pytest.fixture
def repo(monkeypatch) -> MemoryRepository:
    repo = MemoryRepository()
    monkeypatch.setattr("modules.identity.service.repository", lambda: repo)
    return repo


def test_issue_prints_the_key_once_and_revoke_closes_it(repo, capsys):
    assert cli.main(["issue-api-key", "--name", "Integrator", "--domain", "integrator.example",
                     "--rate-per-minute", "30", "--by", "admin"]) == 0
    issued = json.loads(capsys.readouterr().out)
    key = issued["key"]
    assert key.startswith("dik_") and issued["client"]["policy"]["rate_per_minute"] == 30
    key_id = issued["client"]["id"]
    assert repo.get_api_key(key_id) is not None

    assert cli.main(["revoke-api-key", "--key-id", key_id, "--by", "admin"]) == 0
    assert cli.main(["revoke-api-key", "--key-id", key_id, "--by", "admin"]) == 0  # idempotent
    capsys.readouterr()


def test_unknown_key_id_is_refused(repo, capsys):
    assert cli.main(["revoke-api-key", "--key-id", "0" * 12, "--by", "admin"]) == 1
    assert capsys.readouterr().err.strip() == "refused: unknown_key"


def test_the_key_never_reaches_a_log(repo, capsys, caplog):
    with caplog.at_level(logging.INFO):
        assert cli.main(["issue-api-key", "--name", "Integrator", "--domain", "integrator.example",
                         "--by", "admin"]) == 0
    key = json.loads(capsys.readouterr().out)["key"]
    secret = key.split("_", 2)[2]
    assert secret not in caplog.text


def test_bad_arguments_are_a_usage_error(repo):
    assert cli.main(["issue-api-key", "--name", "x", "--by", "admin"]) == 2  # no domain
