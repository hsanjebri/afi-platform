"""`python -m modules.dalila_api mcp [--transport stdio|sse|streamable-http]`.

stdio reads the key from `DALILA_API_KEY`; the HTTP transports read `Authorization: Bearer` from each request.
The admin key issuance stays in `python -m modules.identity issue-api-key`: this command exposes no key route.
"""
import argparse
import sys

from modules.dalila_api.adapters.mcp import build_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m modules.dalila_api")
    commands = parser.add_subparsers(dest="command", required=True)
    mcp = commands.add_parser("mcp", help="run the read-only MCP server")
    mcp.add_argument("--transport", choices=["stdio", "sse", "streamable-http"], default="stdio")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else 2
    build_server().run(args.transport)
    return 0


if __name__ == "__main__":
    sys.exit(main())
