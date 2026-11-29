"""Replay reports: numbers, digests and codes only, in an unbroken sequence-numbered chain.

A report holds no prompt, reply, option or name. The chain is a directory of JSON files named
`<seq>-<digest8>.json`; `save_report` refuses any `seq` other than the next one, and `chain_gap`
tells the CI gate where a chain breaks (gap, duplicate, or a sequence below 1).
"""
import hashlib
import json
from pathlib import Path

from kernel.config import get_settings
from modules.inference.contract import ReplayReport

PACKAGED_REGISTRY = Path(__file__).with_name("registry.yaml")
_DEFAULT_DIR = Path(__file__).resolve().parents[2] / "reports" / "replay"


def reports_dir() -> Path:
    configured = get_settings().inference.replay_reports_dir
    return Path(configured) if configured is not None else _DEFAULT_DIR


def registry_sha256(path: Path) -> str:
    """sha256 of the file's bytes: one byte of difference changes it."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def packaged_registry_sha256() -> str:
    return registry_sha256(PACKAGED_REGISTRY)


def read_reports(directory: Path | None = None) -> list[ReplayReport]:
    base = Path(directory) if directory is not None else reports_dir()
    if not base.is_dir():
        return []
    found = [ReplayReport.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(base.glob("*.json"))]
    return sorted(found, key=lambda r: r.seq)


def chain_gap(reports: list[ReplayReport]) -> int | None:
    """The first sequence number the chain should hold but does not (gap, duplicate, seq < 1); None if sound."""
    for expected, report in enumerate(sorted(reports, key=lambda r: r.seq), start=1):
        if report.seq != expected:
            return expected
    return None


def write_report(report: ReplayReport, directory: Path | None = None) -> ReplayReport:
    """Append `report`; refuses a `seq` other than max(seq) + 1 (the first one is 1)."""
    base = Path(directory) if directory is not None else reports_dir()
    existing = read_reports(base)
    expected = max((r.seq for r in existing), default=0) + 1
    if report.seq != expected:
        raise ValueError(f"report seq must be {expected}")
    base.mkdir(parents=True, exist_ok=True)
    target = base / f"{report.seq:04d}-{report.candidate_registry_sha256[:8]}.json"
    target.write_text(json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    return report


def save_report(report: ReplayReport) -> ReplayReport:
    return write_report(report)


def last_report_for(sha256: str, directory: Path | None = None) -> ReplayReport | None:
    matching = [r for r in read_reports(directory) if r.candidate_registry_sha256 == sha256]
    return max(matching, key=lambda r: r.seq) if matching else None
