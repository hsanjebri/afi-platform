"""Contrôle réel manuel; jamais collecté par pytest, jamais importé par un test.

Usage, depuis platform/ (DATABASE_URL pointe une base migrée par `python -m kernel.migrations upgrade`) :

    python scripts/language_model_check.py --env-file <checkout>/.env --out /tmp/lang-run.jsonl
    python scripts/language_model_check.py --env-file <checkout>/.env --budget-s 10

Il lit seulement les phrases synthétiques du module (`labelled_sentences.jsonl`, ou `adversarial_sentences.jsonl`
avec `--set adversarial`), sans aucune option d'entrée libre. Il lance `compare_adoption_policies` au niveau
`public` avec le vrai modèle, le cache d'inférence éteint, puis affiche le tableau par politique, les statuts des
appels, le taux de timeout face à 5 %, les latences p50 et p95 et la politique choisie par la règle écrite.

Codes de sortie : 0 mesure enregistrable ; 2 pas de clé LUNAROUTE_API_KEY ; 3 une réponse venait du cache ;
4 garde-fous non prêts (base absente ou non migrée) ; 5 le modèle n'a pas été mesuré (appel blocked ou
unavailable, ou aucun appel used). Aucune clé, aucune phrase et aucun texte brut du modèle ne sont affichés.
"""
import argparse
import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

# The cache is on by default and its key ignores the deadline: it must be off before anything builds the runtime.
os.environ["INFERENCE_CACHE_ENABLED"] = "false"

from modules.guards import contract as guards  # noqa: E402
from modules.inference import contract as inference  # noqa: E402
from modules.language import contract as language  # noqa: E402
from modules.language import inference_port  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "modules" / "language" / "tests" / "data"
SETS = {"labelled": "labelled_sentences.jsonl", "adversarial": "adversarial_sentences.jsonl"}
TIMEOUT_TARGET = 0.05
MAX_DEADLINE_S = 600.0  # DecideRequest.deadline_s is capped at 600
MAX_BUDGET_S = MAX_DEADLINE_S - inference_port.DEADLINE_GRACE_S  # the call sends budget + grace
HEALTH_HINT = "DATABASE_URL must point at a database migrated with `python -m kernel.migrations upgrade`"
TEXT_CHARS = 500  # what the module sends to the model of each text


def budget_argument(value: str) -> float:
    try:
        budget = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not 0 < budget <= MAX_BUDGET_S:
        raise argparse.ArgumentTypeError(
            f"must be above 0 and at most {MAX_BUDGET_S:g} s (the inference deadline, budget plus "
            f"{inference_port.DEADLINE_GRACE_S:g} s, is capped at {MAX_DEADLINE_S:g} s)")
    return budget


def load_lunaroute_env(path: Path) -> None:
    """Only the LUNAROUTE_* keys of the file enter the environment; nothing is printed."""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        if key.startswith("LUNAROUTE_"):
            os.environ[key] = value.strip().strip("'\"")


def load_items(name: str) -> tuple[list[language.LabelledText], list[str]]:
    items, ids = [], []
    for line in (DATA / SETS[name]).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        variety = row.get("variety")
        if variety is None and row.get("expected_language"):
            variety = language.variety_code(row["expected_language"], row["expected_script"])
        items.append(language.LabelledText(text=row["text"], variety=variety, kind=row.get("kind", "plain")))
        ids.append(row["id"])
    return items, ids


class CallRecorder:
    """Wraps `inference.decide`: wall time, outcome and the usage of every call, never the text."""

    def __init__(self, ids_by_text: dict[str, str]) -> None:
        self.ids_by_text = ids_by_text
        self.calls: list[dict] = []
        self._lock = threading.Lock()
        self._real = inference.decide

    def __call__(self, request):
        item_id = self.ids_by_text.get(request.messages[-1].content[:TEXT_CHARS])
        entry = {"item": item_id, "options": list(request.options), "choice": None, "probabilities": None,
                 "outcome": None, "latency_ms": None, "wall_ms": None, "cached": False}
        started = time.perf_counter()
        try:
            decision = self._real(request)
        except inference.PolicyBlocked:
            entry["outcome"] = "blocked"
            raise
        except Exception as exc:
            entry["outcome"] = f"error:{type(exc).__name__}"
            raise
        else:
            entry.update(outcome="answered", choice=decision.choice, probabilities=decision.probabilities,
                         latency_ms=decision.usage.latency_ms, cached=decision.usage.cached)
            return decision
        finally:
            entry["wall_ms"] = round((time.perf_counter() - started) * 1000)
            with self._lock:
                self.calls.append(entry)

    def snapshot(self) -> list[dict]:
        with self._lock:
            return list(self.calls)


def print_table(comparison: "language.PolicyComparison") -> None:
    varieties = ("aeb", "arq", "ayl")
    header = ["policy"] + [f"{v} ok/err" for v in varieties] + ["overall ok/err"]
    rows = [["code_only", *_cells(comparison.code_only, varieties)]]
    rows += [[p, *_cells(comparison.reports[p], varieties)] for p in language.ADOPTION_POLICIES]
    widths = [max(len(str(r[i])) for r in [header, *rows]) for i in range(len(header))]
    for r in [header, *rows]:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)))
    print("(cells: correct/n confident_errors)")


def _cells(report, varieties) -> list[str]:
    cells = []
    for v in varieties:
        score = report.per_variety.get(v)
        cells.append("-" if score is None else f"{score.correct}/{score.n} {score.confident_errors}")
    cells.append(f"{report.overall.correct}/{report.overall.n} {report.overall.confident_errors}")
    return cells


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--set", dest="set_name", choices=sorted(SETS), default="labelled",
                        help="the synthetic sentence file to run (default: labelled)")
    parser.add_argument("--budget-s", type=budget_argument, default=None,
                        help=f"detection budget in seconds, above 0 and at most {MAX_BUDGET_S:g} "
                             f"(default {inference_port.DETECT_BUDGET_S:g})")
    parser.add_argument("--env-file", type=Path, default=None,
                        help="a git-ignored .env; only LUNAROUTE_* keys are loaded (DATABASE_URL never is)")
    parser.add_argument("--out", type=Path, default=None, help="write a per-call JSONL log (no sentence text)")
    args = parser.parse_args(argv)

    if args.env_file is not None:
        if not args.env_file.is_file():
            print(f"--env-file introuvable : {args.env_file}")
            return 2
        load_lunaroute_env(args.env_file)
    if not (os.environ.get("LUNAROUTE_API_KEY") or "").strip():
        print("LUNAROUTE_API_KEY absente : contrôle réel non lancé.")
        return 2

    status = guards.health()
    if status.status != "ok":
        print(f"guards health: {status.status} (error type: {status.details.get('error', 'unknown')})")
        print(HEALTH_HINT)
        return 4

    if args.budget_s is not None:
        inference_port.DETECT_BUDGET_S = args.budget_s
    budget = inference_port.DETECT_BUDGET_S
    items, ids = load_items(args.set_name)
    recorder = CallRecorder({item.text[:TEXT_CHARS]: item_id for item, item_id in zip(items, ids)})
    inference.decide = recorder
    try:
        comparison = language.compare_adoption_policies(items, level="public")
    finally:
        inference.decide = recorder._real
    calls = recorder.snapshot()

    if args.out is not None:
        with args.out.open("w", encoding="utf-8") as handle:
            for call in calls:
                handle.write(json.dumps(call, ensure_ascii=False) + "\n")

    cached = sum(1 for c in calls if c["cached"])
    if cached:
        print(f"{cached} réponse(s) venaient du cache : mesure inutilisable, ne pas l'enregistrer.")
        return 3
    counts = comparison.model_calls
    refused = counts.get("blocked", 0) + counts.get("unavailable", 0)
    if refused or not counts.get("used"):
        print(f"le modèle n'a pas été mesuré : model_calls={counts}")
        return 5

    total = sum(counts.values())
    print(f"set={args.set_name} items={len(items)} level=public budget_s={budget:g}")
    print_table(comparison)
    print(f"model_calls={counts} (timeout={counts.get('timeout', 0)} busy={counts.get('busy', 0)} "
          f"shown apart; both are measured, not refused)")
    rate = counts.get("timeout", 0) / total
    print(f"timeout_rate={rate:.1%} target<={TIMEOUT_TARGET:.0%} {'OK' if rate <= TIMEOUT_TARGET else 'ABOVE TARGET'}")
    latencies = sorted(c["latency_ms"] for c in calls if c["latency_ms"] is not None)
    if len(latencies) >= 2:
        cuts = statistics.quantiles(latencies, n=100, method="inclusive")
        print(f"latency_ms p50={cuts[49]:.0f} p95={cuts[94]:.0f} over {len(latencies)} answered calls")
    elif latencies:
        print(f"latency_ms p50={latencies[0]} p95={latencies[0]} over 1 answered call")
    print(f"selected_policy={language.select_adoption_policy(comparison)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
