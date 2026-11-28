"""Command line of the Dalila ontology: `rebuild`, `check`, `verify`, `reasoner-selftest`.

Exit codes: 0 ok, 1 failure, 2 usage. Output holds counts, versions and reason codes only, never a label or a query.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from rdflib import Graph

from modules.dalila_ontology import abox, reasoner, service
from modules.dalila_ontology.graph import build_graph
from modules.dalila_ontology.settings import get_ontology_settings
from modules.dalila_ontology.vocabulary import load_vocabulary

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2
PROBES = Path(__file__).with_name("probes")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # usage text only; exit code 2
        self.print_usage(sys.stderr)
        raise SystemExit(EXIT_USAGE)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m modules.dalila_ontology")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in ("rebuild", "check"):
        sub.add_parser(name).add_argument("--json", action="store_true", dest="as_json")
    sub.add_parser("verify")
    sub.add_parser("reasoner-selftest")
    return parser


def _fail(error: BaseException) -> int:
    reason = getattr(error, "reason", None)
    suffix = f" ({reason})" if reason else ""
    print(f"error: {type(error).__name__}{suffix}", file=sys.stderr)
    return EXIT_FAILED


def _consistent(graph: Graph) -> bool:
    settings = get_ontology_settings()
    return reasoner.check_consistency(
        graph, timeout_s=settings.reasoner_timeout_s, memory_mb=settings.reasoner_memory_mb).consistent


def _selftest() -> int:
    consistent_probe = Graph().parse(PROBES / "consistent.ttl", format="turtle")
    inconsistent_probe = Graph().parse(PROBES / "inconsistent.ttl", format="turtle")
    synthetic = abox.load_synthetic_input()
    full = build_graph(load_vocabulary(), synthetic.facts, synthetic.amenity_kinds,
                       synthetic.service_categories).graph
    checks = (("consistent_probe", consistent_probe, True), ("inconsistent_probe", inconsistent_probe, False),
              ("generated_graph", full, True))
    failed = False
    for name, graph, expected in checks:
        ok = _consistent(graph) is expected
        print(f"{name}: {'ok' if ok else 'wrong answer'}")
        failed = failed or not ok
    return EXIT_FAILED if failed else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exit_:
        return EXIT_USAGE if exit_.code not in (0, None) else EXIT_OK
    try:
        if args.command == "rebuild":
            report = service.rebuild()
            print(report.model_dump_json() if args.as_json else
                  f"loaded version={report.version[:12]} triples={report.triples} zones={report.zones}")
            return EXIT_OK
        if args.command == "check":
            report = service.check()
            print(report.model_dump_json() if args.as_json else f"consistent={report.consistent}")
            return EXIT_OK if report.consistent else EXIT_FAILED
        if args.command == "verify":
            same = service.verify_same_concept()
            print(f"same_concept={same}")
            return EXIT_OK if same else EXIT_FAILED
        return _selftest()
    except Exception as error:
        return _fail(error)


if __name__ == "__main__":
    sys.exit(main())
