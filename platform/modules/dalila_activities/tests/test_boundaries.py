"""Read-only scans of the module's production files: no model call, no foreign internals, no holders, no document text in a log."""
import ast
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parents[1]
FILES = sorted(p for p in MODULE_DIR.rglob("*.py") if "tests" not in p.relative_to(MODULE_DIR).parts)

FORBIDDEN_WORDS = ("lot_holders", "promoter", "original_name")
FORBIDDEN_IMPORTS = ("modules.inference", "httpx", "requests", "openai", "anthropic", "urllib.request", "socket")
# names that carry what a document, a reviewer or a caller wrote: never part of a log line or an exception
TEXT_NAMES = {"text", "page_text", "ocr_text", "quote", "condition", "content", "body", "file_name", "stored_name",
              "activity", "query"}
LOG_CALLS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "print"}


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imported(tree: ast.Module) -> list[str]:
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module)
            names.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _is_or_under(name: str, root: str) -> bool:
    return name == root or name.startswith(root + ".")


def _names_in(node: ast.AST) -> set[str]:
    found = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            found.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            found.add(sub.attr)
    return found


def test_scan_covers_the_production_files():
    names = {p.name for p in FILES}
    assert {"contract.py", "review.py", "ingest.py", "checks.py", "http.py", "sql.py"} <= names
    assert not any(p.name.startswith("test_") for p in FILES)


def test_module_never_names_lot_holders():
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for word in FORBIDDEN_WORDS:
            assert word not in text, f"{path.name} names {word}"


def test_module_imports_no_model_or_network_client():
    for path in FILES:
        for name in _imported(_tree(path)):
            for root in FORBIDDEN_IMPORTS:
                assert not _is_or_under(name, root), f"{path.name} imports {name}"


def _foreign_targets(tree: ast.Module) -> list[str]:
    """Every module a file imports from another module of `modules`, as dotted names (`from a import b` gives a.b)."""
    targets = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            targets.extend(f"{node.module}.{alias.name}" for alias in node.names)
            targets.append(node.module)
        elif isinstance(node, ast.Import):
            targets.extend(alias.name for alias in node.names)
    return [t for t in targets if _is_or_under(t, "modules") and not _is_or_under(t, "modules.dalila_activities")]


def test_only_contracts_of_other_modules_are_imported():
    seen = 0
    for path in FILES:
        for target in _foreign_targets(_tree(path)):
            parts = target.split(".")
            if len(parts) == 2:  # `modules.<other>` alone: only as the left side of `from modules.<other> import contract`
                continue
            assert parts[2] == "contract", f"{path.name} imports {target}"
            seen += 1
    assert seen >= 3  # dalila_data and audit really are imported, through contract.py


def test_no_document_text_in_a_log_line_or_an_exception():
    checked = 0
    for path in FILES:
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                call = node.exc
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                if name not in LOG_CALLS:
                    continue
                call = node
            else:
                continue
            checked += 1
            arguments = [*call.args, *(kw.value for kw in call.keywords)]
            used = set().union(*(_names_in(a) for a in arguments)) if arguments else set()
            assert not used & TEXT_NAMES, f"{path.name}:{node.lineno} puts {sorted(used & TEXT_NAMES)} in a call"
    assert checked > 20  # the scan really visited the raises and prints of the module
