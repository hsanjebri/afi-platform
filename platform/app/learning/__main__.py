"""Command line of the Dalila learning loop: `run [--date YYYY-MM-DD] [--sets DIR] [--json]` and
`undo <term> --by <identifier>`.

Exit codes of `run`: 0 completed or already completed, 1 deferred, 2 usage. `undo`: 0 withdrawn, 1 unknown term,
2 usage. The probe is built the same way as the worker's. Output holds counts, dates and reason codes, never
visitor text beyond the term asked for.
"""
import argparse
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from app.learning.probe import DalilaMappingProbe
from kernel.config import REPO_ROOT
from modules.dalila_learning import contract

EXIT_OK, EXIT_NOT_DONE, EXIT_USAGE = 0, 1, 2


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # usage text only; exit code 2
        self.print_usage(sys.stderr)
        raise SystemExit(EXIT_USAGE)


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("date attendue : AAAA-MM-JJ") from None


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m app.learning")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    run = sub.add_parser("run", help="lancer la nuit d'apprentissage")
    run.add_argument("--date", type=_day, default=None, dest="on_date")
    run.add_argument("--sets", default=str(REPO_ROOT / "eval"))
    run.add_argument("--json", action="store_true", dest="as_json")
    undo = sub.add_parser("undo", help="annuler un synonyme appris")
    undo.add_argument("term")
    undo.add_argument("--by", required=True)
    return parser


def _summary(report: contract.NightReport) -> str:
    if report.state == "deferred":
        return f"nuit du {report.date} différée : motif={report.deferred_reason}, rien n'est publié"
    if report.state == "already_completed":
        return (f"nuit du {report.date} déjà faite : publiés={report.published} rejetés={report.rejected}")
    return f"nuit du {report.date} terminée : publiés={report.published} rejetés={report.rejected}"


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return EXIT_USAGE if exit_.code not in (0, None) else EXIT_OK
    if args.command == "undo":
        try:
            decision = contract.undo(args.term, by=args.by)
        except contract.UnknownTerm:
            print("aucun synonyme appris pour ce terme")
            return EXIT_NOT_DONE
        except ValueError:
            print("--by doit nommer l'auteur de l'annulation", file=sys.stderr)
            return EXIT_USAGE
        print(f"synonyme annulé : {decision.term} ; le terme est bloqué pour tout concept")
        return EXIT_OK
    report = contract.run_night(evaluator=DalilaMappingProbe.from_sets(Path(args.sets)), on_date=args.on_date)
    print(report.model_dump_json() if args.as_json else _summary(report))
    return EXIT_NOT_DONE if report.state == "deferred" else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
