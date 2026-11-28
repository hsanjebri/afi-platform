"""Command line of the Dalila semantic module: `sync [--force] [--json]`.

Exit codes: 0 indexed or up to date, 1 no ontology, busy or failed, 2 usage. Output holds counts, versions and
reason codes only, never a label.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from modules.dalila_semantic import service

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # usage text only; exit code 2
        self.print_usage(sys.stderr)
        raise SystemExit(EXIT_USAGE)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m modules.dalila_semantic")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    command = sub.add_parser("sync")
    command.add_argument("--force", action="store_true")
    command.add_argument("--json", action="store_true", dest="as_json")
    return parser


def _summary(report) -> str:
    version = report.version[:12] if report.version else "aucune"
    if report.status == "indexed":
        return (f"index des concepts mis a jour : version={version} concepts={report.concepts} "
                f"documents={report.documents} ignores={report.skipped} supprimes={report.deleted}")
    if report.status == "up_to_date":
        return f"index des concepts deja a jour : version={version} documents={report.documents}"
    if report.status == "no_ontology":
        return "aucune ontologie chargee : rien a indexer"
    if report.status == "busy":
        return "une synchronisation est deja en cours"
    return f"echec de la synchronisation : motif={report.reason}"


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return EXIT_USAGE if exit_.code not in (0, None) else EXIT_OK
    report = service.sync_concepts(force=args.force)
    print(report.model_dump_json() if args.as_json else _summary(report))
    return EXIT_OK if report.status in ("indexed", "up_to_date") else EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
