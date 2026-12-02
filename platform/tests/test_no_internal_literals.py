"""No module outside proc_rules may type the internal evaluation threshold (#62).

The 15 of AFI's evaluation target is an internal rule: it has a value only after a person validates it, and only
proc_rules reads it. A literal 15 in a statement that names an evaluation would let a computation bypass the gate.
Scans every module (tests excluded: they assert expected numbers) and the standalone scripts of data/rassed.
"""
import ast
from pathlib import Path

import pytest

PLATFORM = Path(__file__).resolve().parents[1]
SCRIPTS = PLATFORM.parent / "data" / "rassed" / "scripts"
THRESHOLD = 15
SIMPLE = (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Return, ast.Expr, ast.Assert)


def violations(source: str, filename: str = "<memory>") -> list[tuple[int, str]]:
    """(line, text) of each statement holding the number 15 together with a name or key that says `eval`."""
    tree = ast.parse(source, filename)
    lines = source.splitlines()
    found: list[tuple[int, str]] = []

    def check(node: ast.AST) -> None:
        text = ast.get_source_segment(source, node) or ""
        has_number = any(isinstance(n, ast.Constant) and not isinstance(n.value, bool)
                         and isinstance(n.value, (int, float)) and n.value == THRESHOLD for n in ast.walk(node))
        if has_number and "eval" in text.lower():
            found.append((node.lineno, lines[node.lineno - 1].strip()))

    for node in ast.walk(tree):
        if isinstance(node, SIMPLE):
            check(node)
        elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
            check(node.test)
        elif isinstance(node, ast.comprehension):
            for cond in node.ifs:
                check(cond)
    return sorted(set(found))


def scanned_files() -> list[Path]:
    files = []
    for path in (PLATFORM / "modules").rglob("*.py"):
        parts = path.relative_to(PLATFORM / "modules").parts
        if parts[0] == "proc_rules" or "tests" in parts:
            continue
        files.append(path)
    files += sorted(SCRIPTS.glob("*.py"))
    return files


def test_the_scan_covers_the_modules_that_used_to_hold_the_literal():
    names = {p.name for p in scanned_files()}
    assert {"service.py", "tracking_xlsx.py", "import_tracking.py"} <= names
    assert not any("proc_rules" in p.parts for p in scanned_files())


def test_no_module_or_script_outside_proc_rules_types_the_threshold():
    bad = {}
    for path in scanned_files():
        hits = violations(path.read_text(encoding="utf-8"), str(path))
        if hits:
            bad[str(path.relative_to(PLATFORM.parent))] = hits
    assert bad == {}, f"the evaluation threshold must come from proc_rules.internal_rule_days: {bad}"


@pytest.mark.parametrize("source", [
    'r["dg"] = r["evaluation_days"] > 15',
    "late = evaluation_days >= 15",
    "if eval_days > 15:\n    pass",
    "evaluation_due = sent + timedelta(days=15)",
    "return {'dg_authorization_needed': eval_days > 15 if eval_days is not None else None}",
    "flags = [d for d in evaluation_days if d > 15]",
])
def test_the_scan_catches_a_re_added_literal(tmp_path, source):
    mutated = tmp_path / "mutant.py"          # a temporary file standing for a module that re-adds the literal
    mutated.write_text(source + "\n", encoding="utf-8")
    assert violations(mutated.read_text(encoding="utf-8")) != []


@pytest.mark.parametrize("source", [
    'r["dg"] = r["evaluation_days"] > limit',
    "contract_days = 150",
    "timeout = 15  # seconds",
    "x = evaluation_days + 16",
    "n = 15\nlimit = rules.internal_rule_days('r')",
    'text = "15 jours"  # evaluation',
])
def test_the_scan_does_not_flag_clean_code(source):
    assert violations(source + "\n") == []
