import json

import pytest

from modules.dalila_widget import __main__ as cli
from modules.dalila_widget import service
from modules.dalila_widget.store import MemoryKeyStore


@pytest.fixture
def env(monkeypatch):
    store = MemoryKeyStore()
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service.audit, "record", lambda event: event)


def run(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def issue(capsys, origin="https://one.example", *extra):
    code, out, _ = run(capsys, "issue", "--site", "One", "--origin", origin, "--by", "admin", *extra)
    assert code == 0
    return json.loads(out)


def test_issue_prints_key_once_and_list_hides_it(env, capsys):
    issued = issue(capsys, "https://one.example", "--rate-limit", "7")
    assert issued["key"].startswith("dlw_") and issued["record"]["rate_limit_per_minute"] == 7
    code, out, _ = run(capsys, "list")
    assert code == 0 and issued["key"] not in out and "secret" not in out
    row = json.loads(out)
    assert row["key_id"] == issued["record"]["key_id"] and row["legacy_origin_only"] is False


def test_issue_with_several_origins(env, capsys):
    code, out, _ = run(capsys, "issue", "--site", "S", "--origin", "https://a.example",
                       "--origin", "https://b.example", "--by", "admin")
    assert code == 0 and json.loads(out)["record"]["allowed_origins"] == ["https://a.example", "https://b.example"]


def test_legacy_origin_only_on_then_off(env, capsys):
    key_id = issue(capsys)["record"]["key_id"]
    code, out, _ = run(capsys, "legacy-origin-only", "--key-id", key_id, "--on", "--rate-limit", "3", "--by", "admin")
    record = json.loads(out)
    assert code == 0 and record["legacy_origin_only"] is True and record["legacy_origin_rate_limit_per_minute"] == 3
    code, out, _ = run(capsys, "list")
    assert json.loads(out)["legacy_origin_only"] is True
    code, out, _ = run(capsys, "legacy-origin-only", "--key-id", key_id, "--off", "--by", "admin")
    assert code == 0 and json.loads(out)["legacy_origin_only"] is False


def test_revoke_then_second_revoke_exits_1(env, capsys):
    key_id = issue(capsys)["record"]["key_id"]
    code, out, _ = run(capsys, "revoke", "--key-id", key_id, "--by", "admin")
    assert code == 0 and json.loads(out)["revoked_by"] == "admin"
    code, _, err = run(capsys, "revoke", "--key-id", key_id, "--by", "admin")
    assert code == 1 and "already_revoked" in err
    code, _, err = run(capsys, "legacy-origin-only", "--key-id", key_id, "--on", "--by", "admin")
    assert code == 1


def test_refusals_exit_1_with_reason(env, capsys):
    issue(capsys)
    code, _, err = run(capsys, "issue", "--site", "Two", "--origin", "https://one.example", "--by", "admin")
    assert code == 1 and "origin_taken" in err
    code, _, err = run(capsys, "issue", "--site", "Two", "--origin", "https://two.example", "--rate-limit", "601",
                       "--by", "admin")
    assert code == 1 and "rate_limit_out_of_range" in err
    code, _, err = run(capsys, "revoke", "--key-id", "0" * 12, "--by", "admin")
    assert code == 1 and "unknown_key" in err


@pytest.mark.parametrize("argv", [
    [], ["bogus"], ["issue", "--site", "S", "--by", "a"], ["issue", "--origin", "https://a.example", "--by", "a"],
    ["revoke", "--key-id", "x"], ["legacy-origin-only", "--key-id", "x", "--by", "a"],
    ["legacy-origin-only", "--key-id", "x", "--on", "--off", "--by", "a"],
    ["issue", "--site", "S", "--origin", "https://a.example", "--rate-limit", "abc", "--by", "a"],
])
def test_bad_arguments_exit_2(env, capsys, argv):
    assert run(capsys, *argv)[0] == 2
