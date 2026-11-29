"""The only place a night run of the learning loop starts: `python -m app.dalila_learning_night run`, and the
worker task `dalila_learning.night_run`. Both build the same required evaluator (`dalila_accuracy`).

Exit codes of `run`: 0 completed or already_ran, 1 deferred, failed or skipped_running, 2 usage.
"""
import sys
from datetime import datetime

from app.evaluation.dalila_score import dalila_accuracy
from modules.dalila_learning import contract
from modules.dalila_learning.contract import NightReport


def run(now: datetime | None = None) -> NightReport:
    """One night run with the real evaluator; defers (publishes nothing) when the evaluator cannot run."""
    return contract.run_night(evaluate=dalila_accuracy, now=now)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["run"]:
        print("usage: python -m app.dalila_learning_night run", file=sys.stderr)
        return 2
    report = run()
    print(report.model_dump_json())
    return 0 if report.status in ("completed", "already_ran") else 1


if __name__ == "__main__":
    raise SystemExit(main())
