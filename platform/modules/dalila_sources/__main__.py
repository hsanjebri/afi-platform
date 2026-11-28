"""Command line: `python -m modules.dalila_sources run` runs the reader once and prints the report as JSON.

The report holds counts, source ids, outcomes and reason codes only, never fetched text. Exit code 0 when the run
completed, 1 when it did not (failed or skipped, or an unexpected error), 2 for a usage error.
"""
import json
import logging
import sys

from modules.dalila_sources import service

USAGE = "usage: python -m modules.dalila_sources run"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["run"]:
        print(USAGE, file=sys.stderr)
        return 2
    logger = logging.getLogger("modules.dalila_sources")
    handler = logging.StreamHandler(sys.stderr)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        report = service.run_sources("manual")
    except Exception as exc:  # noqa: BLE001 - the class name only
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        logger.removeHandler(handler)
    print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
    return 0 if report.status == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
