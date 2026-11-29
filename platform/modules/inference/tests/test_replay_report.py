"""Report schema, sequence chain and digests. A report never holds text."""
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kernel.config import get_settings
from modules.inference import contract, reports
from modules.inference.contract import Comparison, ReplayReport

SECRET = "SECRET-REPLY-TEXT-42"


def comparison(**kw) -> Comparison:
    base = dict(agreement=1.0, similarity=0.5, numbers_preserved=1, numbers_expected=2, cost_usd=0.01,
                tokens=10, latency_ms=5, cost_known=True, spend_unknown=0)
    return Comparison(**{**base, **kw})


def report(seq: int, sha: str = "a" * 64) -> ReplayReport:
    return ReplayReport(seq=seq, recorded_at=datetime(2026, 11, 29, tzinfo=UTC), registry_fingerprint="f" * 64,
                        candidate_registry_sha256=sha, recordings=1, rows=[comparison()])


@pytest.fixture
def chain_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("INFERENCE_REPLAY_REPORTS_DIR", str(tmp_path))
    return tmp_path


def test_report_has_no_text_field():
    strings = {(m.__name__, n) for m in (Comparison, ReplayReport) for n, f in m.model_fields.items()
               if f.annotation in (str, str | None)}
    # digests and one error code: nothing that can carry a reply, an option or a prompt
    assert strings == {("Comparison", "error_kind"), ("ReplayReport", "registry_fingerprint"),
                       ("ReplayReport", "candidate_registry_sha256")}


def test_report_json_contains_no_reply():
    row = comparison(error_kind="PolicyBlocked")
    blob = ReplayReport(seq=1, recorded_at=datetime.now(UTC), registry_fingerprint="f" * 64,
                        candidate_registry_sha256="a" * 64, recordings=1, rows=[row]).model_dump_json()
    assert SECRET not in blob and "PolicyBlocked" in blob


def test_save_assigns_next_sequence(tmp_path):
    reports.write_report(report(1), tmp_path)
    reports.write_report(report(2), tmp_path)
    assert [r.seq for r in reports.read_reports(tmp_path)] == [1, 2]
    for bad in (2, 4, 1):
        with pytest.raises(ValueError):
            reports.write_report(report(bad), tmp_path)
    assert [p.name for p in sorted(tmp_path.glob("*.json"))][0].startswith("0001-")


def test_save_first_report_must_be_one(tmp_path):
    with pytest.raises(ValueError):
        reports.write_report(report(2), tmp_path)


def test_sequence_chain_rejects_gap_and_duplicate():
    assert reports.chain_gap([]) is None
    assert reports.chain_gap([report(1), report(2), report(3)]) is None
    assert reports.chain_gap([report(1), report(3)]) == 2
    assert reports.chain_gap([report(1), report(1)]) == 2
    assert reports.chain_gap([report(2)]) == 1
    assert reports.chain_gap([ReplayReport.model_construct(seq=0)]) == 1  # seq < 1


def test_last_report_for_digest(tmp_path):
    reports.write_report(report(1, "a" * 64), tmp_path)
    reports.write_report(report(2, "b" * 64), tmp_path)
    reports.write_report(report(3, "a" * 64), tmp_path)
    assert reports.last_report_for("a" * 64, tmp_path).seq == 3
    assert reports.last_report_for("c" * 64, tmp_path) is None


def test_contract_save_and_read_use_the_configured_directory(chain_dir):
    get_settings.cache_clear()
    try:
        saved = contract.save_report(report(1, "d" * 64))
        assert [r.seq for r in contract.reports()] == [saved.seq]
        assert contract.last_report_for("d" * 64).seq == 1
    finally:
        get_settings.cache_clear()


def test_candidate_digest_changes_with_one_byte(tmp_path):
    path = tmp_path / "registry.yaml"
    path.write_bytes(b"version: 1\n")
    first = reports.registry_sha256(path)
    path.write_bytes(b"version: 2\n")
    assert reports.registry_sha256(path) != first and len(first) == 64


def test_registry_fingerprint_is_packaged_registry_digest():
    assert reports.packaged_registry_sha256() == reports.registry_sha256(
        Path(contract.__file__).with_name("registry.yaml"))
