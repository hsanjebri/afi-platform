"""The registry gate in a throwaway git repository: it compares the BASE revision's digest."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_registry_reports.py"
REGISTRY = "registry.yaml"
REPORTS = "reports"
SECRET = "SECRET-MODEL-NAME-55"
BASE_BYTES = f"version: 1\nmodels: [{SECRET}]\n".encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def report(seq: int, digest: str) -> dict:
    return {"seq": seq, "recorded_at": "2026-11-29T00:00:00Z", "registry_fingerprint": "f" * 64,
            "candidate_registry_sha256": digest, "recordings": 0, "rows": []}


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        *args], check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / REGISTRY).write_bytes(BASE_BYTES)
    git("add", ".")
    git("commit", "-q", "-m", "base")
    git("branch", "base")
    (tmp_path / REPORTS).mkdir()
    return tmp_path


def write_report(repo: Path, seq: int, digest: str) -> None:
    (repo / REPORTS / f"{seq:04d}-{digest[:8]}.json").write_text(json.dumps(report(seq, digest)))


def run(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--base-ref", "base", "--registry", REGISTRY,
                           "--reports", REPORTS], cwd=repo, capture_output=True, text=True, check=False)


def change_registry(repo: Path) -> None:
    (repo / REGISTRY).write_bytes(BASE_BYTES + b"# changed\n")


def test_gate_passes_when_registry_unchanged(repo):
    result = run(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_gate_fails_when_registry_changes_without_report(repo):
    change_registry(repo)
    assert run(repo).returncode == 1
    write_report(repo, 1, sha(b"some other registry"))  # any file under reports/ proves nothing
    assert run(repo).returncode == 1


def test_gate_passes_with_report_on_base_digest(repo):
    change_registry(repo)
    write_report(repo, 1, sha(BASE_BYTES))
    result = run(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_gate_rejects_a_digest_recomputed_after_the_change(repo):
    change_registry(repo)
    write_report(repo, 1, sha(BASE_BYTES + b"# changed\n"))
    assert run(repo).returncode == 1


def test_gate_requires_the_latest_report_to_be_on_the_base_digest(repo):
    change_registry(repo)
    write_report(repo, 1, sha(BASE_BYTES))
    write_report(repo, 2, sha(b"another"))
    assert run(repo).returncode == 1


def test_gate_fails_on_sequence_gap(repo):
    change_registry(repo)
    write_report(repo, 1, sha(BASE_BYTES))
    write_report(repo, 3, sha(BASE_BYTES))
    result = run(repo)
    assert result.returncode == 1 and "seq 2" in result.stdout


def test_gate_never_prints_registry_content(repo):
    change_registry(repo)
    for outcome in (run(repo),):
        assert SECRET not in outcome.stdout + outcome.stderr
    write_report(repo, 1, sha(BASE_BYTES))
    ok = run(repo)
    assert SECRET not in ok.stdout + ok.stderr and "changed" not in ok.stdout.replace("registry changed", "")
