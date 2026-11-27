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


def _or_backtest(args: argparse.Namespace) -> int:
    _use_json(args)
    from app.demo import backtest_report
    try:
        backtest_report(args.tenders, args.as_of, args.truth_date, args.board_session)
    except ValueError as e:
        print(f"Refusé : {e}", file=sys.stderr)
        return 2
    return 0


LEVEL_FR = {"escalation": "ESCALADE", "overdue": "EN RETARD", "due": "ÉCHÉANCE", "reminder": "RAPPEL"}


def _alerts(args: argparse.Namespace) -> int:
    _use_json(args)
    from modules.proc_contracts.contract import list_alerts
    alerts = list_alerts(args.as_of, args.level, args.n)
    if not alerts:
        print("Aucune alerte.")
    for a in alerts:
        print(f"[{LEVEL_FR[a.level]:<10}] {a.message}  ({a.kind}, {a.rule_status}, {a.source})")
    print()
    print(f"{len(alerts)} alerte(s). Information seulement : aucune notification n'est envoyée.")
    return 0


def _record_step(args: argparse.Namespace) -> int:
    from modules.proc_contracts.contract import EventRejected, LifecycleEvent, ReadOnlyStore, record_event
    try:
        rec = record_event(LifecycleEvent(lot_id=args.lot_id, step=args.step, on=args.on, recorded_by=args.by,
                                          confirmed=args.confirm, correction=args.correction, note=args.note))
    except (EventRejected, ReadOnlyStore) as e:
        print(f"Refusé : {e}", file=sys.stderr)
        return 2
    print(rec.model_dump_json(indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Arabic/French labels on Windows consoles
    sys.stderr.reconfigure(encoding="utf-8")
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

    p = sub.add_parser("or-backtest", help="replay tenders as known on a past day and compare with what happened")
    p.add_argument("tenders", nargs="*", type=int, default=[1, 2, 3, 4, 5])
    p.add_argument("--as-of", type=date.fromisoformat, required=True, help="backtest day (YYYY-MM-DD)")
    p.add_argument("--truth-date", type=date.fromisoformat, default=None, help="outcome known on (default today)")
    p.add_argument("--board-session", nargs="*", type=date.fromisoformat, default=None,
                   help="real board session dates to use instead of the default calendar")
    p.add_argument("--json", action="store_true", help="read tenders from data/rassed/clean instead of the DB")
    p.set_defaults(func=_or_backtest)

    p = sub.add_parser("alerts", help="list active J120 / checkpoint / art. 72 alerts")
    p.add_argument("--as-of", type=date.fromisoformat, default=None, help="reference date (YYYY-MM-DD)")
    p.add_argument("--level", nargs="*", choices=list(LEVEL_FR), default=None)
    p.add_argument("--n", type=int, default=None, help="only this tender number")
    p.add_argument("--json", action="store_true", help="read tenders from data/rassed/clean instead of the DB")
    p.set_defaults(func=_alerts)

    from modules.proc_contracts.contract import STEPS
    p = sub.add_parser("record-step", help="record a completed step for a lot (human confirmation required)")
    p.add_argument("lot_id", help='lot id, e.g. "12" or "11.2"')
    p.add_argument("step", choices=STEPS)
    p.add_argument("on", type=date.fromisoformat, help="date the step happened (YYYY-MM-DD)")
    p.add_argument("--by", required=True, help="who confirms")
    p.add_argument("--confirm", action="store_true", help="I confirm this step happened (BF18)")
    p.add_argument("--correction", action="store_true", help="replace a date already recorded")
    p.add_argument("--note", default=None)
    p.set_defaults(func=_record_step)

    args = parser.parse_args(argv)
    from app.bus import connected
    with connected("cli", consume=False):
        return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
