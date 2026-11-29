"""Admin command line of identity: `issue-api-key` and `revoke-api-key`.

Exit codes: 0 done, 1 refused or failed (the reason code is printed), 2 usage error. `issue-api-key` prints the
key once; no other command prints a key or its hash. The administrator is `--by`, an identifier, never a name.
No route exposes these commands.
"""
import argparse
import json
import sys

from modules.identity import contract
from modules.identity.contract import IntegratorPolicy, UnknownApiKey

EXIT_OK, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m modules.identity")
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue-api-key", help="issue an integrator key (printed once)")
    issue.add_argument("--name", required=True)
    issue.add_argument("--domain", action="append", required=True, dest="domains")
    issue.add_argument("--allow-no-origin", action="store_true")
    issue.add_argument("--rate-per-minute", type=int, default=60)
    issue.add_argument("--scope", action="append", dest="scopes")
    issue.add_argument("--by", required=True)
    revoke = commands.add_parser("revoke-api-key", help="revoke an integrator key")
    revoke.add_argument("--key-id", required=True)
    revoke.add_argument("--by", required=True)
    return parser


def _run(args: argparse.Namespace) -> int:
    if args.command == "issue-api-key":
        kwargs = {"scopes": args.scopes} if args.scopes else {}
        policy = IntegratorPolicy(domains=args.domains, allow_no_origin=args.allow_no_origin,
                                  rate_per_minute=args.rate_per_minute, **kwargs)
        issued = contract.issue_api_key(args.name, policy, issued_by=args.by)
        print(json.dumps({"key": issued.key, "client": issued.client.model_dump(mode="json")}, sort_keys=True))
    else:
        contract.revoke_api_key(args.key_id, revoked_by=args.by)
        print(json.dumps({"key_id": args.key_id, "revoked": True}, sort_keys=True))
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else EXIT_USAGE
    try:
        return _run(args)
    except UnknownApiKey:
        print("refused: unknown_key", file=sys.stderr)
        return EXIT_REFUSED
    except Exception as exc:  # noqa: BLE001 - the type only: messages can carry connection strings
        print(f"failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
