"""Command line of the specification reader: `extract` and `status`.

Exit codes: `extract` 0 when every document is read, already read or restored, 1 when a document failed, 2 for a
usage error, an unknown zone, an unknown document or a refused extraction. Output holds counts and reason codes only,
never page text, a quote or a file name.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from modules.dalila_activities import service
from modules.dalila_activities.contract import DocumentNotFound, ExtractionRefused, ZoneNotFound

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2
_GOOD = {"read", "already_read", "restored"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m modules.dalila_activities")
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract", help="read the specification documents of a zone")
    extract.add_argument("--zone", type=int, required=True)
    extract.add_argument("--document-id", type=int, default=None)
    extract.add_argument("--documents-dir", type=Path, default=None)
    status = commands.add_parser("status", help="summary of a zone's table")
    status.add_argument("--zone", type=int, required=True)
    return parser


def _refusal(reason: str) -> int:
    print(f"refused: {reason}", file=sys.stderr)
    return EXIT_USAGE


def _extract(args: argparse.Namespace) -> int:
    try:
        report = service.extract_zone(args.zone, documents_dir=args.documents_dir, document_id=args.document_id)
    except ZoneNotFound:
        return _refusal("zone_not_found")
    except DocumentNotFound:
        return _refusal("document_not_found")
    except ExtractionRefused as refused:
        return _refusal(refused.reason)
    for document in report.documents:
        print(json.dumps({
            "zone_document_id": document.zone_document_id, "outcome": document.outcome, "pages": document.pages,
            "ocr_pages": document.ocr_pages, "unread_pages": document.unread_pages,
            "rows_proposed": document.rows_proposed, "skipped_clauses": document.skipped_clauses,
        }, sort_keys=True))
    return EXIT_OK if all(d.outcome in _GOOD for d in report.documents) else EXIT_FAILED


def _status(args: argparse.Namespace) -> int:
    try:
        table = service.get_zone_table(args.zone)
    except ZoneNotFound:
        return _refusal("zone_not_found")
    confirmation = table.confirmation
    print(json.dumps({
        "zone_code": table.zone_code,
        "documents": sum(1 for d in table.documents if d.current),
        "rows": dict(sorted(Counter(row.state for row in table.rows).items())),
        "fingerprint": table.pending_fingerprint,
        "confirmation_id": None if confirmation is None else confirmation.id,
        "confirmation_current": table.confirmation_current,
        "unread_pages": table.unread_pages,
        "unread_documents": table.unread_documents,
        "vocabulary_status": table.vocabulary_status,
    }, sort_keys=True))
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else EXIT_USAGE
    try:
        return _extract(args) if args.command == "extract" else _status(args)
    except Exception as exc:  # noqa: BLE001 - the type only: messages can carry connection strings or document text
        print(f"failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
