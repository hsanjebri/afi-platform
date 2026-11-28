"""Pseudonymised demo data set built from AFI's real clean files (#44).

For the hosted demo: the real tenders, steps and dates, with
- every awardee name replaced by a label ("Titulaire A", "Titulaire B"...), the same name always getting the
  same label, in order of first appearance; "غير مثمر" (unsuccessful) is a status marker, not a name, and stays;
- every contract amount and plan estimate rounded to two significant figures (15 061 735,738 TND -> 15 000 000);
- every row labelled `"dataset": "démo"` and the folder labelled by DEMO.md.

The name-to-label table is never written. After writing, the output is read back and checked: if any real
awardee name is found anywhere in it, the files are removed and DemoLeak is raised. The output belongs outside
git (data/rassed/demo/ is ignored); only this code and its tests are committed.
"""
import json
import math
import re
import shutil
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kernel.config import resolve

LABEL = "démo"
UNSUCCESSFUL = "غير مثمر"
TENDERS_FILE = "tenders_2026.json"
PLAN_FILE = "plan_2026.json"
DEFAULT_OUT = Path("data/rassed/demo")
BANNER = (
    "# Données de démonstration (démo)\n\n"
    "Ce dossier est généré par `rassed demo-data` (`proc_importers.demo`) à partir du suivi AFI réel :\n"
    "- les noms des titulaires sont remplacés par des libellés (« Titulaire A », « Titulaire B »…) ;\n"
    "- les montants et les estimations sont arrondis à deux chiffres significatifs ;\n"
    "- chaque ligne porte `\"dataset\": \"démo\"`.\n\n"
    "Les étapes et les dates sont réelles. Ne pas versionner ce dossier ; ne pas le présenter comme exact.\n"
)


class DemoLeak(RuntimeError):
    """A real name was found in the demo output; the output was removed."""


@dataclass(frozen=True)
class DemoReport:
    out_dir: Path
    tender_lots: int
    plan_items: int
    awardees_replaced: int          # distinct names replaced
    amounts_rounded: int            # amount and estimate values rounded


def round_significant(value: float | int | None, digits: int = 2) -> float | None:
    """Round to `digits` significant figures, half away from zero; None and 0 unchanged."""
    if value is None or value == 0:
        return value
    if not math.isfinite(value):
        raise ValueError("amount is not a finite number")
    magnitude = math.floor(math.log10(abs(value)))
    step = 10 ** (magnitude - digits + 1)
    rounded = math.floor(abs(value) / step + 0.5) * step
    return float(math.copysign(rounded, value))


def awardee_label(index: int) -> str:
    """0 -> "Titulaire A", 25 -> "Titulaire Z", 26 -> "Titulaire AA"..."""
    letters = string.ascii_uppercase
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = letters[rest] + name
    return f"Titulaire {name}"


def pseudonymise_tenders(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str], int]:
    """Return (demo rows, real names replaced, amounts rounded). Pure: the input is not changed."""
    labels: dict[str, str] = {}
    rounded = 0
    out = []
    for r in sorted(rows, key=lambda x: (x.get("row") or 0)):
        row = dict(r)
        name = row.get("awardee")
        if isinstance(name, str) and name.strip() and name.strip() != UNSUCCESSFUL:
            key = name.strip()
            if key not in labels:
                labels[key] = awardee_label(len(labels))
            row["awardee"] = labels[key]
        if row.get("amount_tnd") is not None:
            row["amount_tnd"] = round_significant(row["amount_tnd"])
            rounded += 1
        row["dataset"] = LABEL
        out.append(row)
    return out, list(labels), rounded


def pseudonymise_plan(data: dict[str, list[dict[str, Any]]]) -> tuple[dict[str, list[dict[str, Any]]], int]:
    rounded = 0
    out: dict[str, list[dict[str, Any]]] = {}
    for group, rows in data.items():
        out[group] = []
        for r in rows:
            row = dict(r)
            if row.get("estimated_cost_kdt") is not None:
                row["estimated_cost_kdt"] = round_significant(row["estimated_cost_kdt"])
                rounded += 1
            row["dataset"] = LABEL
            out[group].append(row)
    return out, rounded


def _refuse(source_clean: Path, out_dir: Path) -> None:
    real = resolve(Path("data/rassed")).resolve()
    target = out_dir.resolve()
    if target in (real, real / "clean", real / "raw") or target == source_clean.resolve() \
            or source_clean.resolve() in target.parents:
        raise ValueError("refusing to write the demo set over AFI's own data folders")
    clean = out_dir / "clean"
    if clean.exists() and any(p.is_file() for p in clean.rglob("*")):
        raise ValueError(f"refusing to overwrite {clean}: remove it first")


def write_demo_dataset(source_clean: Path, out_dir: Path) -> DemoReport:
    """Read the real clean JSON in `source_clean`, write the demo set to `out_dir`/clean and `out_dir`/DEMO.md."""
    source_clean, out_dir = Path(source_clean), Path(out_dir)
    _refuse(source_clean, out_dir)
    rows = json.loads((source_clean / TENDERS_FILE).read_text(encoding="utf-8"))
    plan = json.loads((source_clean / PLAN_FILE).read_text(encoding="utf-8"))
    demo_rows, names, rounded_tenders = pseudonymise_tenders(rows)
    demo_plan, rounded_plan = pseudonymise_plan(plan)

    clean = out_dir / "clean"
    clean.mkdir(parents=True, exist_ok=True)
    (clean / TENDERS_FILE).write_text(json.dumps(demo_rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (clean / PLAN_FILE).write_text(json.dumps(demo_plan, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "DEMO.md").write_text(BANNER, encoding="utf-8")

    leaked = [n for n in names if _found(n, out_dir)]
    if leaked:
        shutil.rmtree(clean, ignore_errors=True)
        (out_dir / "DEMO.md").unlink(missing_ok=True)
        raise DemoLeak(f"{len(leaked)} real name(s) still present in the demo output; nothing was kept")
    return DemoReport(out_dir=out_dir, tender_lots=len(demo_rows),
                      plan_items=sum(len(v) for v in demo_plan.values()),
                      awardees_replaced=len(names), amounts_rounded=rounded_tenders + rounded_plan)


def _found(name: str, out_dir: Path) -> bool:
    """The name as a whole word, any case ("CES" is found in '"awardee": "CES"', not in "supplies_services")."""
    pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
    return any(pattern.search(p.read_text(encoding="utf-8")) for p in out_dir.rglob("*") if p.is_file())
