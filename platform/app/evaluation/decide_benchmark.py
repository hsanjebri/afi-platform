"""Banc d'essai des modèles de décision : mesure un modèle sur un jeu, puis dérive le seuil par du code.

    python -m app.evaluation.decide_benchmark --task language.detect --model lunaroute.chat --out DIR [--live]

Pour chaque élément du jeu (`eval/decide/`), la requête est construite par le constructeur de production du
module consommateur (`build_decide_request`) : le banc mesure ce que la production envoie. Elle est servie par
UN modèle nommé (`inference.decide_on`), à travers la même barrière de protection : le niveau des données n'est
jamais relâché et un élément confidentiel est refusé dès le chargement du jeu. Le rapport JSON porte les deux
empreintes (modèle, requête de sonde) que le registre vérifie avant d'appliquer un seuil.

Sans `--live`, aucun modèle n'est appelé : une réponse de substitution déterministe fait tourner la chaîne et le
rapport est étiqueté « simulé » (jamais appliqué). `--live` refuse les jeux synthétiques. Ce n'est pas un test
pytest : un test sauté fait échouer la CI. Le seuil n'entre pas seul dans le registre : l'opérateur en reprend le
bloc, que le test du registre relit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.evaluation.loader import SetValidationError, load_set
from app.evaluation.models import DecideItem, EvalSet
from app.evaluation.thresholds import MIN_ACCEPTED, TARGET_PRECISION, Sample, derive_threshold
from kernel.config import REPO_ROOT
from modules.agent import contract as agent
from modules.dalila_ontology.contract import NAMESPACE, Concept
from modules.dalila_semantic import contract as semantic
from modules.inference import contract as inference
from modules.language import contract as language
from modules.proc_assistant.contract import briefing_agent_spec

FORMAT = "afi-decide-bench/1"
SETS_DIR = REPO_ROOT / "eval" / "decide"
_OPTION = re.compile(r"^(?P<label>.+) \[(?P<name>[A-Za-z][A-Za-z0-9]*)\]$")


class BenchmarkRefused(ValueError):
    """The run is refused before any model is called."""


Decide = Callable[[inference.DecideRequest, str], inference.Decision]


@dataclass(frozen=True)
class BenchTask:
    task: str
    set_file: str
    build: Callable[[DecideItem], tuple[inference.DecideRequest, str]]  # the production request, the right choice
    probe: Callable[[], inference.DecideRequest]


def _language_request(item: DecideItem) -> tuple[inference.DecideRequest, str]:
    return language.build_decide_request(item.text, list(item.options), level=item.level), item.expected


def _concept_request(item: DecideItem) -> tuple[inference.DecideRequest, str]:
    candidates = []
    for option in item.options:
        if option == semantic.NONE_OPTION:
            continue
        found = _OPTION.match(option)
        if found is None:
            raise BenchmarkRefused(f"item {item.id}: option not written as « label [Name] »")
        candidates.append(Concept(iri=NAMESPACE + found["name"], kind="class", class_iri=None,
                                  pref_labels={"fr": found["label"]}, alt_labels=[], zone_code=None,
                                  tool_kind=None, service_category=None, amenity_ids=[]))
    request = semantic.build_decide_request(item.text, candidates)
    if item.expected not in request.options:
        raise BenchmarkRefused(f"item {item.id}: expected is not an option the production builder writes")
    return request, item.expected


def _briefing_spec():
    # the Director General's briefing with every route: the variant the threshold is measured on
    return briefing_agent_spec("fr", can_read_risk=True)


def _route_request(item: DecideItem) -> tuple[inference.DecideRequest, str]:
    spec = _briefing_spec()
    by_name = {r.name: r.description for r in spec.routes}
    if item.expected not in by_name:
        raise BenchmarkRefused(f"item {item.id}: expected is not a route of the briefing")
    # the briefing runs on confidential data: production labels the question so, and so does the benchmark
    return agent.build_decide_request(spec, item.text, "confidential"), by_name[item.expected]


TASKS: dict[str, BenchTask] = {
    "language.detect": BenchTask("language.detect", "language_detect.yaml", _language_request,
                                 language.probe_decide_request),
    "dalila.concept_decide": BenchTask("dalila.concept_decide", "concept_decide.yaml", _concept_request,
                                       semantic.probe_decide_request),
    "proc.briefing_route": BenchTask("proc.briefing_route", "briefing_route.yaml", _route_request,
                                     lambda: agent.probe_decide_request(_briefing_spec())),
}


def offline_decide(request: inference.DecideRequest, model: str) -> inference.Decision:
    """A deterministic stand-in that calls nothing: it only exercises the pipeline, and what it yields is « simulé »."""
    digest = hashlib.sha256(f"{inference.request_fingerprint(request)}\x1f{model}".encode()).digest()
    options = list(request.options)
    choice = options[digest[0] % len(options)]
    p = 0.5 + digest[1] / 512  # in [0.5, 1.0)
    rest = (1.0 - p) / (len(options) - 1)
    usage = inference.CallUsage(provider="fake", model=model, latency_ms=0, trace_id="offline")
    return inference.Decision(task=request.task, choice=choice, usage=usage,
                              probabilities={o: (p if o == choice else rest) for o in options})


def load_items(task: BenchTask, sets_dir: Path = SETS_DIR) -> EvalSet:
    eval_set = load_set(sets_dir / task.set_file, languages=(), world={}, root=sets_dir)
    if eval_set.task != "decide":
        raise BenchmarkRefused(f"{task.set_file}: not a decide set")
    return eval_set


def run_benchmark(task: BenchTask, eval_set: EvalSet, model: str, *, decide: Decide, live: bool,
                  target: str = TARGET_PRECISION, min_accepted: int = MIN_ACCEPTED,
                  now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> dict[str, Any]:
    """Run every item on `model` and build the report. Nothing of an item's text is kept in the report."""
    if live and eval_set.synthetic:
        raise BenchmarkRefused("un jeu synthétique ne peut pas produire une mesure en direct")
    samples: list[Sample] = []
    rows: list[dict[str, Any]] = []
    errors: dict[str, int] = {}
    for item in eval_set.items:
        request, expected = task.build(item)
        try:
            decision = decide(request, model)
            if decision.usage.model != model:
                raise BenchmarkRefused("served by another model")
        except Exception as exc:  # noqa: BLE001 - one failed item is counted by class name, never by message
            errors[type(exc).__name__] = errors.get(type(exc).__name__, 0) + 1
            continue
        probability = decision.probabilities[decision.choice]
        correct = decision.choice == expected
        samples.append(Sample(probability, correct))
        rows.append({"item": item.id, "probability": probability, "correct": correct})
    basis = "measured" if live else "simulated"
    stamp = now().strftime("%Y%m%dT%H%M%SZ")
    report_id = f"{task.task}.{model}.{stamp}.{hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:8]}"
    derived = derive_threshold(samples, target, min_accepted)
    model_fp = inference.model_fingerprint(model)
    request_fp = inference.request_fingerprint(task.probe())
    block = None
    if derived is not None:
        block = {"value": derived.value, "model": model, "model_fingerprint": model_fp,
                 "request_fingerprint": request_fp, "basis": basis,
                 "report": report_id if live else f"simulated:{report_id}", "accepted": derived.accepted}
    return {
        "format": FORMAT, "report_id": report_id, "task": task.task, "model": model, "basis": basis,
        "model_fingerprint": model_fp, "request_fingerprint": request_fp, "set_id": eval_set.set_id,
        "set_version": eval_set.version, "target": str(target), "min_accepted": min_accepted,
        "items": len(eval_set.items), "answered": len(samples), "errors": errors, "samples": rows,
        "derived": None if derived is None else {"value": derived.value, "accepted": derived.accepted,
                                                 "correct": derived.correct, "precision": derived.precision},
        "registry_block": block,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.decide_benchmark",
        description="Mesure un modèle de décision sur son jeu et dérive le seuil de confiance.")
    parser.add_argument("--task", choices=sorted(TASKS), required=True)
    parser.add_argument("--model", required=True, help="identifiant du modèle dans le registre")
    parser.add_argument("--out", type=Path, required=True, metavar="DIR", help="dossier du rapport JSON")
    parser.add_argument("--sets", type=Path, default=SETS_DIR, metavar="DIR")
    parser.add_argument("--target", default=TARGET_PRECISION, help="précision cible (défaut : 0.90, à confirmer)")
    parser.add_argument("--live", action="store_true",
                        help="appelle vraiment le modèle ; sans cela le rapport est « simulé »")
    return parser


def main(argv: list[str] | None = None, *, decide: Decide | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    try:
        spec = next((m for m in inference.list_models() if m.id == args.model), None)
        if spec is None:
            raise BenchmarkRefused(f"modèle inconnu du registre : {args.model!r}")
        if args.live and spec.provider == "fake":
            raise BenchmarkRefused("--live refusé : le modèle est le fournisseur de test")
        task = TASKS[args.task]
        eval_set = load_items(task, args.sets)
        run_decide = decide if decide is not None else (inference.decide_on if args.live else offline_decide)
        report = run_benchmark(task, eval_set, args.model, decide=run_decide, live=args.live, target=args.target)
    except (BenchmarkRefused, SetValidationError, ValueError, inference.InferenceError) as exc:
        print(f"Refusé : {exc}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{report['report_id']}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    label = "mesuré" if args.live else "simulé"
    value = report["derived"]["value"] if report["derived"] else "aucun seuil"
    print(f"{report['task']} / {report['model']} : {label}, {report['answered']}/{report['items']} réponses, "
          f"seuil {value} -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
