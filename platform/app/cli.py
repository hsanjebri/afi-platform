"""Command line: `rassed <command>`."""
import argparse
import os
import sys
from datetime import date
from pathlib import Path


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


def _demo_data(args: argparse.Namespace) -> int:
    from kernel.config import get_settings, resolve
    from modules.proc_importers.contract import write_demo_dataset
    from modules.proc_importers.demo import DemoLeak
    try:
        r = write_demo_dataset(get_settings().clean_dir, resolve(args.out))
    except (ValueError, DemoLeak) as e:
        print(f"demo-data : {e}", file=sys.stderr)
        return 2
    print(f"Jeu de démo écrit dans {r.out_dir} : {r.tender_lots} lots, {r.plan_items} lignes du plan, "
          f"{r.awardees_replaced} titulaire(s) remplacé(s), {r.amounts_rounded} montant(s) arrondi(s). "
          "Ne pas versionner ce dossier.")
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


STATUS_FR = {"new": "nouvelle", "acknowledged": "prise en compte", "resolved": "close"}


def _stored_alerts(args: argparse.Namespace) -> int:
    from modules.proc_contracts.contract import list_stored_alerts
    if args.level and len(args.level) > 1:
        print("Refusé : --stored accepte un seul --level", file=sys.stderr)
        return 2
    alerts = list_stored_alerts(args.status, args.level[0] if args.level else None, args.n)
    if not alerts:
        print("Aucune alerte enregistrée.")
    for a in alerts:
        print(f"#{a.id:<4} [{LEVEL_FR[a.level]:<10}] {STATUS_FR[a.status]:<15} {a.message}"
              f"  (depuis le {a.first_raised_at:%d/%m/%Y}, vue le {a.last_seen_at:%d/%m/%Y})")
    print()
    print(f"{len(alerts)} alerte(s) enregistrée(s). Prendre en compte : rassed ack <id> --by \"...\"")
    return 0


def _audit(args: argparse.Namespace) -> int:
    from modules.audit.contract import list_events, render_line
    try:
        events = list_events(args.target, module=args.module, limit=args.limit)
    except ValueError as e:
        print(f"Refusé : {e}", file=sys.stderr)
        return 2
    if not events:
        print("Aucune entrée d'audit.")
    for e in events:
        print(f"#{e.id} {render_line(e, args.lang)}")
    return 0


def _ack(args: argparse.Namespace) -> int:
    from modules.proc_contracts.contract import AlertNotFound, AlertRejected, ReadOnlyStore, acknowledge_alert
    try:
        a = acknowledge_alert(args.alert_id, args.by, args.note)
    except (AlertNotFound, AlertRejected, ReadOnlyStore) as e:
        print(f"Refusé : {e}", file=sys.stderr)
        return 2
    print(f"Alerte #{a.id} prise en compte par {args.by.strip()}. Rien n'a été envoyé ni notifié.")
    return 0


def _alerts(args: argparse.Namespace) -> int:
    if args.stored:
        return _stored_alerts(args)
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


DEMO_DATA_OUT = Path("data/rassed/demo")

def _import_legal(args: argparse.Namespace) -> int:
    from modules.proc_legal import contract as legal
    failed = 0
    for path in args.paths:
        try:
            source, preamble_chars = legal.load_source_file(path)
            if source.fictitious and not args.fictitious:
                print(f"{path} : Refusé : texte fictif, ajouter --fictitious", file=sys.stderr)
                failed += 1
                continue
            report = legal.import_source(source, preamble_chars)
            print(report.model_dump_json())
        except (legal.SourceRefused, legal.VersionConflict) as e:
            print(f"{path} : Refusé : {e.reason}", file=sys.stderr)
            failed += 1
        except Exception as e:  # class name only: a message could carry legal text
            print(f"{path} : Échec : {type(e).__name__}", file=sys.stderr)
            failed += 1
    return 2 if failed else 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Arabic/French labels on Windows consoles
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="rassed")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import-afi", help="load data/rassed/clean into PostgreSQL (schema proc_contracts)")
    p.add_argument("--from-raw", action="store_true", help="regenerate clean JSON from data/rassed/raw first")
    p.set_defaults(func=_import_afi)

    p = sub.add_parser("demo-data", help="build the pseudonymised demo set (names replaced, amounts rounded)")
    p.add_argument("--out", type=Path, default=DEMO_DATA_OUT,
                   help="output folder (default data/rassed/demo, ignored by git)")
    p.set_defaults(func=_demo_data)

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
    p.add_argument("--stored", action="store_true", help="list stored alerts with their status (database)")
    p.add_argument("--status", choices=list(STATUS_FR), default=None, help="with --stored: only this status")
    p.set_defaults(func=_alerts)

    p = sub.add_parser("ack", help="acknowledge a stored alert (human action: nothing is sent)")
    p.add_argument("alert_id", type=int)
    p.add_argument("--by", required=True, help="who acknowledges")
    p.add_argument("--note", default=None)
    p.set_defaults(func=_ack)

    p = sub.add_parser("audit", help="list the audit trail, newest first (read only)")
    p.add_argument("--target", default=None, help='only this target, e.g. "tender:12"')
    p.add_argument("--module", default=None, help="only this module")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--lang", choices=["fr", "ar"], default="fr")
    p.set_defaults(func=_audit)

    from modules.proc_contracts.contract import EVENT_ORDER
    p = sub.add_parser("record-step", help="record a completed step for a lot (human confirmation required)")
    p.add_argument("lot_id", help='lot id, e.g. "12" or "11.2"')
    p.add_argument("step", choices=EVENT_ORDER)
    p.add_argument("on", type=date.fromisoformat, help="date the step happened (YYYY-MM-DD)")
    p.add_argument("--by", required=True, help="who confirms")
    p.add_argument("--confirm", action="store_true", help="I confirm this step happened (BF18)")
    p.add_argument("--correction", action="store_true", help="replace a date already recorded")
    p.add_argument("--note", default=None)
    p.set_defaults(func=_record_step)

    p = sub.add_parser("import-legal", help="load legal text files (YAML) into the versioned corpus")
    p.add_argument("paths", nargs="+", type=Path, help="one YAML file per text, version and language")
    p.add_argument("--fictitious", action="store_true", help="allow files marked fictitious (test texts)")
    p.set_defaults(func=_import_legal)

    args = parser.parse_args(argv)
    from app.bus import connected
    with connected("cli", consume=False):
        return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
