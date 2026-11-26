"""Command line: `rassed <command>`."""
import argparse
import sys


def _import_afi(args: argparse.Namespace) -> int:
    from modules.proc_importers.contract import import_afi
    report = import_afi(from_raw=args.from_raw)
    print(report.model_dump_json(indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Arabic labels on Windows consoles
    parser = argparse.ArgumentParser(prog="rassed")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import-afi", help="load afi_data/clean into PostgreSQL (schema proc_contracts)")
    p.add_argument("--from-raw", action="store_true", help="regenerate clean JSON from afi_data/raw first")
    p.set_defaults(func=_import_afi)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
