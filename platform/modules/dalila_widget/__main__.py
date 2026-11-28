"""Admin command line of the Dalila widget: `issue`, `revoke`, `legacy-origin-only` and `list`.

Exit codes: 0 done, 1 refused (the reason code is printed) or failed, 2 usage error. `issue` prints the key once; no
other command prints a key or its hash. The admin is identified by `--by` (an identifier, never a name).
"""
import argparse
import json
import sys

from modules.dalila_widget import contract
from modules.dalila_widget.contract import KeyRefused, SiteKey

EXIT_OK, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m modules.dalila_widget")
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue", help="issue a site key (printed once)")
    issue.add_argument("--site", required=True)
    issue.add_argument("--origin", action="append", required=True, dest="origins")
    issue.add_argument("--rate-limit", type=int, default=None)
    issue.add_argument("--by", required=True)
    revoke = commands.add_parser("revoke", help="revoke a site key")
    revoke.add_argument("--key-id", required=True)
    revoke.add_argument("--by", required=True)
    legacy = commands.add_parser("legacy-origin-only", help="switch the origin-only access of the legacy route")
    legacy.add_argument("--key-id", required=True)
    mode = legacy.add_mutually_exclusive_group(required=True)
    mode.add_argument("--on", action="store_true")
    mode.add_argument("--off", action="store_true")
    legacy.add_argument("--rate-limit", type=int, default=None)
    legacy.add_argument("--by", required=True)
    commands.add_parser("list", help="list site keys (never the keys)")
    return parser


def _show(record: SiteKey) -> dict:
    return record.model_dump(mode="json")


def _run(args: argparse.Namespace) -> int:
    if args.command == "issue":
        issued = contract.issue_site_key(site=args.site, allowed_origins=args.origins, issued_by=args.by,
                                         rate_limit_per_minute=args.rate_limit)
        print(json.dumps({"key": issued.key, "record": _show(issued.record)}, sort_keys=True))
    elif args.command == "revoke":
        print(json.dumps(_show(contract.revoke_site_key(key_id=args.key_id, revoked_by=args.by)), sort_keys=True))
    elif args.command == "legacy-origin-only":
        record = contract.set_legacy_origin_only(key_id=args.key_id, enabled=args.on, set_by=args.by,
                                                 rate_limit_per_minute=args.rate_limit)
        print(json.dumps(_show(record), sort_keys=True))
    else:
        for record in contract.list_site_keys():
            print(json.dumps(_show(record), sort_keys=True))
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else EXIT_USAGE
    try:
        return _run(args)
    except KeyRefused as refused:
        print(f"refused: {refused.reason}", file=sys.stderr)
        return EXIT_REFUSED
    except Exception as exc:  # noqa: BLE001 - the type only: messages can carry connection strings
        print(f"failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
