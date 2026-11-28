"""Commande `python -m app.evaluation` : charge les jeux, les note et imprime le rapport.

Aucune connexion au bus ni à une base : la commande ne lit que des fichiers.
"""

import argparse
import sys
from fractions import Fraction
from pathlib import Path

from app.evaluation.adapters import RulesCalculationAdapter, ScopeCheckAdapter, SelfTestAdapter
from app.evaluation.loader import SetValidationError, load_all
from app.evaluation.runner import render_json, render_text, run
from kernel.config import REPO_ROOT


def _error_rate(text: str) -> Fraction:
    try:
        rate = Fraction(text)
    except (ValueError, ZeroDivisionError):
        raise argparse.ArgumentTypeError(f"valeur invalide : {text!r}") from None
    if not Fraction(0) <= rate <= Fraction(1):
        raise argparse.ArgumentTypeError("le taux d'erreur doit être compris entre 0 et 1")
    return rate


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        self.exit(2, f"Refusé : {message}\n")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="python -m app.evaluation",
        description="Note les jeux d'évaluation AFI et imprime l'exactitude par langue et par tâche.",
    )
    parser.add_argument("--sets", type=Path, default=REPO_ROOT / "eval", metavar="DIR",
                        help="dossier des jeux (défaut : eval/ à la racine du dépôt)")
    parser.add_argument("--system", choices=("auto", "self-test"), default="auto",
                        help="auto : produit quand il existe, sinon auto-test ; self-test : auto-test partout")
    parser.add_argument("--error-rate", type=_error_rate, default=Fraction(1, 5), metavar="TAUX",
                        help="taux d'erreur de l'auto-test entre 0 et 1 (défaut : 0.2)")
    parser.add_argument("--seed", type=int, default=0, help="graine de l'auto-test (défaut : 0)")
    parser.add_argument("--json", action="store_true", help="imprime le rapport en JSON")
    parser.add_argument("--failures", action="store_true", help="liste les éléments en échec par jeu")
    return parser


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Arabic/French labels on Windows consoles
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    try:
        corpus = load_all(args.sets)
    except SetValidationError as exc:
        print(f"Refusé : {exc}", file=sys.stderr)
        return 2
    report = run(
        corpus,
        mode=args.system,
        self_test=SelfTestAdapter(args.error_rate, args.seed),
        product_adapters=(RulesCalculationAdapter(), ScopeCheckAdapter()),
    )
    if args.json:
        print(render_json(report))
    else:
        print(render_text(report, failures=args.failures), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
