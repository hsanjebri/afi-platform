"""`python -m app.replay`: replay recorded calls against a candidate registry and write the report (#21).

Run from platform/. Prints counts, means and digests only: never a prompt, a reply or an option. By default
the report is appended to the sequence chain (`platform/reports/replay/`); `--no-save` writes nothing.
Replaying and comparing change no registry and approve nothing: changing `registry.yaml` stays a human act,
and the CI gate only checks that a report precedes it.
"""
import argparse
import sys
from pathlib import Path

from modules.inference import contract
from modules.inference.contract import ReplayReport


def summary_lines(report: ReplayReport) -> list[str]:
    rows = report.rows
    n = len(rows)
    errors: dict[str, int] = {}
    for row in rows:
        if row.error_kind:
            errors[row.error_kind] = errors.get(row.error_kind, 0) + 1
    lines = [
        f"report seq={report.seq} recordings={report.recordings}",
        f"fingerprint={report.registry_fingerprint[:12]} candidate={report.candidate_registry_sha256[:12]}",
        f"agreement={sum(r.agreement for r in rows) / n:.3f} similarity={sum(r.similarity for r in rows) / n:.3f}",
        f"numbers={sum(r.numbers_preserved for r in rows)}/{sum(r.numbers_expected for r in rows)}",
        f"cost_usd={sum(r.cost_usd for r in rows):.6f} cost_unknown_rows={sum(not r.cost_known for r in rows)}",
        f"tokens={sum(r.tokens for r in rows)} latency_ms_total={sum(r.latency_ms for r in rows)}",
        f"spend_unknown={sum(r.spend_unknown for r in rows)}",
    ]
    if errors:
        lines.append("errors=" + ",".join(f"{kind}:{count}" for kind, count in sorted(errors.items())))
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.replay", description=__doc__.splitlines()[0])
    parser.add_argument("--ids", type=int, nargs="+", help="replay these recording ids")
    parser.add_argument("--limit", type=int, default=100, help="the most recent recordings to replay (default 100)")
    parser.add_argument("--registry", type=Path, help="candidate registry file (default: the registry in force)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON (numbers and digests)")
    parser.add_argument("--no-save", action="store_true", help="do not write the report to the chain")
    args = parser.parse_args(argv)

    report = contract.replay(args.ids, args.registry, args.limit)
    if report.recordings == 0:
        print("no recordings to replay: nothing compared, no report written")
        return 2
    if not args.no_save:
        report = contract.save_report(report)
    print(report.model_dump_json(indent=2) if args.json else "\n".join(summary_lines(report)))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        from modules.inference.runtime import reset_runtime
        reset_runtime()
    sys.exit(code)
