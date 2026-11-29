"""Command line of the learned synonyms: `list` and `undo <id> --by <who>`.

Exit codes: 0 ok, 1 failure, 2 usage or refused. Output holds the term, the concept, the status and dates only,
never a conversation reference. There is no night command here: the nightly run needs its evaluator (see `app`).
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from modules.dalila_learning import contract

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2
STATUSES = ("staged", "published", "rejected", "withdrawn")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # usage text only; exit code 2
        self.print_usage(sys.stderr)
        raise SystemExit(EXIT_USAGE)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m modules.dalila_learning")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    listing = sub.add_parser("list")
    listing.add_argument("--status", choices=STATUSES)
    listing.add_argument("--limit", type=int, default=100)
    undo = sub.add_parser("undo")
    undo.add_argument("id", type=int)
    undo.add_argument("--by", required=True)
    return parser


def _line(synonym: contract.Synonym) -> str:
    published = synonym.published_on.isoformat() if synonym.published_on else "-"
    withdrawn = synonym.withdrawn_at.date().isoformat() if synonym.withdrawn_at else "-"
    return (f"{synonym.id}\t{synonym.term}\t{synonym.concept.key}\t{synonym.status}\t"
            f"run={synonym.run_date.isoformat()}\tpublished={published}\twithdrawn={withdrawn}")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return EXIT_USAGE if exit_.code not in (0, None) else EXIT_OK
    try:
        if args.command == "list":
            for synonym in contract.list_synonyms(args.status, args.limit):
                print(_line(synonym))
            return EXIT_OK
        synonym = contract.undo(args.id, by=args.by)
        print(f"Retiré : {synonym.id}\t{synonym.term}\t{synonym.concept.key}\t{synonym.status}")
        return EXIT_OK
    except (contract.SynonymNotFound, contract.NotPublished, contract.InvalidActor) as error:
        print(f"Refusé : {type(error).__name__}", file=sys.stderr)
        return EXIT_USAGE
    except contract.AuditPending:
        print("Retrait enregistré, audit en attente : la prochaine exécution le rejouera", file=sys.stderr)
        return EXIT_FAILED
    except Exception as error:
        print(f"error: {type(error).__name__}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
