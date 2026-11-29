import ast
from pathlib import Path

from modules.grounding import contract, reply

MODULES = Path(__file__).resolve().parents[2]


def test_contract_exposes_the_moved_check_unchanged():
    from kernel.telemetry.testing import captured_telemetry
    with captured_telemetry() as captured:
        assert contract.grounding_problems("12", []) == reply.grounding_problems("12", [])
    assert "grounding.grounding_problems" in [span.name for span in captured.spans()]
    assert contract.PROBLEM_KINDS is reply.PROBLEM_KINDS
    assert contract.SEPARATORS is reply.SEPARATORS


def test_no_copy_left_in_proc_assistant():
    for name in ("lexicon", "numerals", "grounding"):
        assert not (MODULES / "proc_assistant" / f"{name}.py").exists()
    definers = []
    for path in MODULES.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "grounding_problems" for n in ast.walk(tree)):
            definers.append(path.relative_to(MODULES).as_posix())
    assert definers == ["grounding/reply.py"]
