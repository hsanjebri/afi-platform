"""Static scan of the module's own files (its tests are excluded: the unshaped control draws text on purpose)."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted(p for p in ROOT.rglob("*.py") if "tests" not in p.relative_to(ROOT).parts)
MODEL_PATHS = ("modules.inference", "modules.agent", "modules.language", "httpx", "requests")


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)  # `from modules.x import contract` also yields modules.x.contract
            names += [f"{node.module}.{alias.name}" for alias in node.names]
    return names


def test_the_scan_sees_the_module():
    names = {p.name for p in FILES}
    assert {"contract.py", "service.py", "textline.py", "render.py", "labels.py", "http.py"} <= names


def test_module_never_imports_a_model_path():
    for path in FILES:
        for name in _imports(path):
            for forbidden in MODEL_PATHS:
                assert name != forbidden and not name.startswith(forbidden + "."), (path.name, name)


def test_only_contract_imports_across_modules():
    own = "modules.dalila_study"
    for path in FILES:
        for name in _imports(path):
            parts = name.split(".")
            if parts[0] == "modules" and len(parts) > 2 and ".".join(parts[:2]) != own:
                assert parts[2] == "contract", (path.name, name)


def test_only_textline_draws_text():
    pattern = re.compile(r"\.(cell|multi_cell|write)\(")
    for path in FILES:
        if path.name == "textline.py":
            continue
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_a_module_package_is_imported_only_for_its_contract():
    """`from modules.x import y` must name `contract`: the pair (module, member) is checked through the expansion."""
    for path in FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                parts = node.module.split(".")
                if parts[0] == "modules" and len(parts) == 2 and node.module != "modules.dalila_study":
                    assert [a.name for a in node.names] == ["contract"], (path.name, node.module)
