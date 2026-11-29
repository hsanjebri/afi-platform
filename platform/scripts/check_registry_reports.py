"""CI gate (#21): a change to the model registry must be preceded by a replay report.

    python platform/scripts/check_registry_reports.py --base-ref origin/main

Run from the repository (paths are relative to its top level). When `registry.yaml` differs from the base
revision, the report with the highest `seq` must replay exactly the registry of the BASE revision (its
`candidate_registry_sha256` is the digest of what the base holds: the report was produced before the change),
and the sequence chain must be unbroken from 1. A digest recomputed after the change would be tautological,
and any file under `reports/` would prove nothing, so neither is accepted.

Output carries sequence numbers and digest prefixes only, never the registry's content.
"""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

DEFAULT_REGISTRY = "platform/modules/inference/registry.yaml"
DEFAULT_REPORTS = "platform/reports/replay"


def _git(top: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(top), *args], capture_output=True, check=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-ref", default="origin/main")
    parser.add_argument("--registry", default=DEFAULT_REGISTRY)
    parser.add_argument("--reports", default=DEFAULT_REPORTS)
    args = parser.parse_args(argv)

    top_run = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    if top_run.returncode != 0:
        print("registry gate: not inside a git repository")
        return 2
    top = Path(top_run.stdout.strip())

    if _git(top, "diff", "--quiet", args.base_ref, "--", args.registry).returncode == 0:
        print("registry gate: registry unchanged against the base revision")
        return 0

    shown = _git(top, "show", f"{args.base_ref}:{args.registry}")
    if shown.returncode != 0:
        print("registry gate: the registry is absent from the base revision (cannot read its digest)")
        return 1
    base_digest = hashlib.sha256(shown.stdout).hexdigest()

    from modules.inference.reports import chain_gap, read_reports
    reports = read_reports(top / args.reports)
    gap = chain_gap(reports)
    if gap is not None:
        print(f"registry gate: the report chain is broken at seq {gap}")
        return 1
    if not reports:
        print(f"registry gate: registry changed but no replay report exists (base digest {base_digest[:12]})")
        return 1
    latest = reports[-1]
    if latest.candidate_registry_sha256 != base_digest:
        print(f"registry gate: the latest report (seq {latest.seq}) does not replay the base registry "
              f"(base digest {base_digest[:12]}, report digest {latest.candidate_registry_sha256[:12]}); "
              "run `python -m app.replay` before changing the registry")
        return 1
    print(f"registry gate: registry changed, preceded by report seq {latest.seq} ({base_digest[:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
