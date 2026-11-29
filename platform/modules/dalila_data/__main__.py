"""Command line of the AFI dump import: `rebuild`, `drop-staging`, `report`.

Exit codes: 0 committed (or done), 1 failed and the Dalila tables are unchanged, 3 another import holds the lock.
Output holds table names, issue kinds and counts only, never a row value or a database URL. The one exception is
`knowledge-pending`, which prints the *redacted* text of the knowledge rows a person still has to review; its output is
confidential and never raw.
"""
import argparse
import hashlib
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.pool import NullPool

from modules.dalila_data import build
from modules.dalila_data.build import IMPORT_LOCK_NAME, StagingError
from modules.dalila_data.contract import ImportReport

EXIT_OK, EXIT_FAILED, EXIT_BUSY = 0, 1, 3


def _engine(database_url: str | None) -> Engine:
    if database_url is None:
        from kernel.db import get_engine
        return get_engine()
    return create_engine(database_url, poolclass=NullPool)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _take_lock(engine: Engine) -> Connection | None:
    """Session-level try-lock on a dedicated connection that the caller closes; None when it is held elsewhere."""
    conn = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    try:
        granted = conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:name))"), {"name": IMPORT_LOCK_NAME}).scalar_one()
    except BaseException:
        conn.close()
        raise
    if not granted:
        conn.close()
        return None
    return conn


def _warn(step: str, exc: BaseException) -> None:
    try:
        print(f"warning: {step} failed ({type(exc).__name__}); the next run cleans it up", file=sys.stderr)
    except Exception:  # a closed stderr must not change the exit status
        pass


def _print_report(report: ImportReport, *, header: bool) -> None:
    if header:
        print(f"run {report.run_id}")
        print(f"finished {report.finished_at.isoformat()}")
        print(f"source {report.source_sha256 or 'none'}")
    for table, count in sorted(report.rows.items()):
        print(f"rows {table} {count}")
    for kind, count in sorted(report.issues.items()):
        print(f"issue {kind} {count}")
    print(f"content {report.content_sha256}")


def _locked(engine: Engine, action: Callable[[], int]) -> int:
    try:
        lock = _take_lock(engine)
    except Exception as exc:
        print(f"import failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_FAILED
    if lock is None:
        print("another Dalila import is running", file=sys.stderr)
        return EXIT_BUSY
    try:
        return action()
    finally:
        try:
            lock.close()  # ends the session, which releases the lock
        except Exception as exc:
            _warn("releasing the import lock", exc)


def _rebuild(engine: Engine, args: argparse.Namespace) -> int:
    report: ImportReport | None = None
    code = EXIT_OK
    try:
        sha = _sha256(Path(args.source_file)) if args.source_file else None
        report = build.rebuild(engine, source_sha256=sha)
    except StagingError as exc:
        print(f"rebuild failed: StagingError: {exc}", file=sys.stderr)
        code = EXIT_FAILED
    except Exception as exc:  # never print the text: a database error can quote a value
        print(f"rebuild failed: {type(exc).__name__}", file=sys.stderr)
        code = EXIT_FAILED
    if not args.keep_staging:
        try:
            build.drop_staging(engine)
        except Exception as exc:
            _warn("dropping the staging schema", exc)
    if report is not None:
        try:
            _print_report(report, header=False)
        except Exception as exc:
            _warn("printing the report", exc)
    return code


def _drop_staging(engine: Engine, _args: argparse.Namespace) -> int:
    try:
        build.drop_staging(engine)
    except Exception as exc:
        print(f"drop-staging failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


def _report(engine: Engine) -> int:
    from modules.dalila_data.adapters.imported import ImportedSchemaSource
    try:
        report = ImportedSchemaSource(engine).last_import()
    except Exception as exc:
        print(f"report failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_FAILED
    if report is None:
        print("no import yet")
        return EXIT_OK
    _print_report(report, header=True)
    return EXIT_OK


def _knowledge_pending(engine: Engine, args: argparse.Namespace) -> int:
    from modules.dalila_data import service
    from modules.dalila_data.adapters.knowledge import KnowledgeSchemaSource
    try:
        result = service.classify_knowledge(adapter=KnowledgeSchemaSource(engine))
    except Exception as exc:  # never print the text: only the kind of failure
        print(f"knowledge-pending failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_FAILED
    rows = [{"id": p.id, "reason": p.reason, "content_sha256": p.content_sha256, "removed": p.removed,
             "question": p.question, "answer": p.answer, "keywords": p.keywords} for p in result.pending]
    if args.json:
        print(json.dumps({"held": result.held, "pending": rows}, ensure_ascii=False))
        return EXIT_OK
    print("CONFIDENTIAL: redacted text of the rows waiting for review; copy only the id and content_sha256")
    for row in rows:
        removed = ",".join(f"{kind}={count}" for kind, count in sorted(row["removed"].items())) or "none"
        print(f"row {row['id']} {row['reason']} sha256={row['content_sha256']} removed={removed}")
        print(f"  question: {row['question']}")
        print(f"  answer: {row['answer']}")
        if row["keywords"]:
            print(f"  keywords: {row['keywords']}")
    for reason, count in sorted(result.held.items()):
        print(f"held {reason} {count}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m modules.dalila_data")
    commands = parser.add_subparsers(dest="command", required=True)
    rebuild = commands.add_parser("rebuild", help="build the typed tables from the staging schema")
    rebuild.add_argument("--source-file", default=None, help="the dump; only hashed, never written")
    rebuild.add_argument("--keep-staging", action="store_true", help="do not drop the staging schema afterwards")
    drop = commands.add_parser("drop-staging", help="remove the staging schema")
    report = commands.add_parser("report", help="print the counts of the last import")
    pending = commands.add_parser(
        "knowledge-pending",
        help="CONFIDENTIAL: list the active knowledge rows not yet reviewed, with their redacted text and hash")
    pending.add_argument("--json", action="store_true", help="the same listing as one JSON document")
    for sub in (rebuild, drop, report, pending):
        sub.add_argument("--database-url", default=None, help="default: DATABASE_URL")
    args = parser.parse_args(argv)
    try:
        engine = _engine(args.database_url)
    except Exception as exc:  # never print the URL: it carries a password
        print(f"{args.command} failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_FAILED
    try:
        if args.command == "rebuild":
            return _locked(engine, lambda: _rebuild(engine, args))
        if args.command == "drop-staging":
            return _locked(engine, lambda: _drop_staging(engine, args))
        if args.command == "knowledge-pending":
            return _knowledge_pending(engine, args)
        return _report(engine)
    finally:
        engine.dispose()


def _settle_output() -> None:
    """Flush now; a stream that cannot be flushed (closed pipe) is pointed at /dev/null so the interpreter's own flush
    at exit cannot turn a committed import into a failing exit status."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            try:
                os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
            except Exception:
                pass


if __name__ == "__main__":
    status = main()
    _settle_output()
    raise SystemExit(status)
