import ast
import json
import re
import shutil
from pathlib import Path

import pytest

import app.evaluation
from app.evaluation.__main__ import main
from kernel.config import REPO_ROOT

EVAL = REPO_ROOT / "eval"


def make_tree(tmp_path: Path, *sets: str) -> Path:
    """Copie de eval/ réduite aux fichiers de support et aux jeux demandés (chemins relatifs)."""
    root = tmp_path / "eval"
    for support in ("languages.yaml", "worlds/dalila.yaml", *sets):
        target = root / support
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(EVAL / support, target)
    return root


FACT_FR = "dalila/fact_exact/fr.yaml"
CALCULATION = "rassed/calculation/rules.yaml"


def test_prints_table_per_task_and_language(tmp_path, capsys):
    root = make_tree(tmp_path, FACT_FR, "dalila/no_answer/fr.yaml", CALCULATION)
    assert main(["--sets", str(root)]) == 0
    out = capsys.readouterr().out
    assert "Par tâche" in out and "Par langue" in out
    assert "fact_exact" in out and "no_answer" in out and "calculation" in out
    assert "fr" in out
    assert "auto-test (simulé)" in out


def test_banner_only_when_self_test_present(tmp_path, capsys):
    only_product = make_tree(tmp_path / "a", CALCULATION)
    assert main(["--sets", str(only_product)]) == 0
    assert "AUTO-TEST" not in capsys.readouterr().out
    with_self_test = make_tree(tmp_path / "b", CALCULATION, FACT_FR)
    assert main(["--sets", str(with_self_test)]) == 0
    out = capsys.readouterr().out
    assert "AUTO-TEST" in out and "Ce ne sont pas des résultats du produit" in out


def test_invalid_set_exits_2(tmp_path, capsys):
    root = make_tree(tmp_path, FACT_FR)
    path = root / FACT_FR
    path.write_text(path.read_text(encoding="utf-8").replace("synthetic: true\n", ""), encoding="utf-8")
    assert main(["--sets", str(root)]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("Refusé : ")
    assert "dalila/fact_exact/fr.yaml: en-tête: " in captured.err
    assert captured.out == ""


def test_empty_sets_dir_exits_2(tmp_path, capsys):
    root = make_tree(tmp_path)
    assert main(["--sets", str(root)]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("Refusé : ")
    assert "aucun jeu trouvé" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("argv", [["--error-rate", "1.5"], ["--error-rate", "abc"], ["--system", "nope"]])
def test_bad_error_rate_exits_2(argv, capsys):
    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("Refusé : ")
    assert captured.out == ""


def test_json_output_parses(tmp_path, capsys):
    root = make_tree(tmp_path, FACT_FR, CALCULATION)
    assert main(["--sets", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, dict) and data


def test_failures_lists_item_ids(tmp_path, capsys):
    root = make_tree(tmp_path, FACT_FR)
    assert main(["--sets", str(root), "--system", "self-test", "--error-rate", "1", "--failures"]) == 0
    out = capsys.readouterr().out
    assert "Éléments en échec" in out
    assert "dalila.fact_exact.fr" in out
    for n in range(1, 9):
        assert f"    fr.fact.0{n} (auto-test)" in out


def test_output_is_deterministic(tmp_path, capsys):
    root = make_tree(tmp_path, FACT_FR, CALCULATION)
    runs = []
    for _ in range(2):
        assert main(["--sets", str(root), "--failures"]) == 0
        runs.append(capsys.readouterr().out)
    assert runs[0] == runs[1]
    assert runs[0].strip()


_ALLOWED_MODULE_IMPORT = re.compile(r"^modules\.[a-z_]+\.contract(\..+)?$")


def forbidden_module_imports(source: str) -> list[str]:
    """Imports de `modules` qui ne passent pas par `modules.<nom>.contract`."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "modules" or re.fullmatch(r"modules\.[a-z_]+", node.module):
                # `from modules.<name> import contract` is the same as importing its contract;
                # `from modules import <name>` reaches the module itself.
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            else:
                names = [node.module]
        for name in names:
            if (name == "modules" or name.startswith("modules.")) and not _ALLOWED_MODULE_IMPORT.match(name):
                found.append(name)
    return found


@pytest.mark.parametrize(
    "source",
    [
        "from modules import proc_rules",
        "from modules import proc_rules as rules, other",
        "import modules.proc_rules",
        "import modules.proc_rules as rules",
        "import modules",
        "from modules.proc_rules import compute",
        "from modules.proc_rules.internal import compute",
        "import modules.proc_rules.internal",
    ],
)
def test_import_checker_flags_imports_that_skip_the_contract(source):
    assert forbidden_module_imports(source)


@pytest.mark.parametrize(
    "source",
    [
        "from modules.proc_rules.contract import compute",
        "from modules.proc_rules import contract",
        "import modules.proc_rules.contract",
        "import modules.proc_rules.contract as c",
        "from app.evaluation import models",
        "import os",
    ],
)
def test_import_checker_accepts_contract_imports(source):
    assert forbidden_module_imports(source) == []


def test_package_imports_modules_only_through_contracts():
    package = Path(app.evaluation.__file__).parent
    checked = 0
    for path in package.rglob("*.py"):
        if "tests" in path.relative_to(package).parts:
            continue
        checked += 1
        bad = forbidden_module_imports(path.read_text(encoding="utf-8"))
        assert not bad, f"{path.name} importe {bad}"
    assert checked >= 7
