"""Command line: `rassed <command>`."""
import argparse
import os
import sys
from datetime import date


def _use_json(args: argparse.Namespace) -> None:
    if getattr(args, "json", False):
        os.environ["RASSED_TENDER_SOURCE"] = "json"
        from kernel.config import get_settings
        get_settings.cache_clear()


def _import_afi(args: argparse.Namespace) -> int:
    from modules.proc_importers.contract import import_afi
    report = import_afi(from_raw=args.from_raw)
    print(report.model_dump_json(indent=2))
    return 0


def _or_demo(args: argparse.Namespace) -> int:
    _use_json(args)
    from app.demo import run
    run(args.tenders, args.extra_board, args.eval_max)
    return 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Arabic/French labels on Windows consoles
    parser = argparse.ArgumentParser(prog="rassed")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import-afi", help="load data/rassed/clean into PostgreSQL (schema proc_contracts)")
    p.add_argument("--from-raw", action="store_true", help="regenerate clean JSON from data/rassed/raw first")
    p.set_defaults(func=_import_afi)

    p = sub.add_parser("or-demo", help="print critical path, risk, schedule and what-if for tenders")
    p.add_argument("tenders", nargs="*", type=int, default=[10, 11, 12])
    p.add_argument("--extra-board", nargs="*", type=date.fromisoformat, default=[date(2026, 12, 11)],
                   help="extra board session dates for the what-if (YYYY-MM-DD)")
    p.add_argument("--eval-max", type=int, default=30, help="evaluation cap in days for the what-if")
    p.add_argument("--json", action="store_true", help="read tenders from data/rassed/clean instead of the DB")
    p.set_defaults(func=_or_demo)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
