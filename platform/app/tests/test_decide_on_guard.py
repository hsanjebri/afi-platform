"""`decide_on` measures one named model: it is for the benchmark only, never a production path (#24)."""
import ast
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[2]
ALLOWED = (PLATFORM / "modules" / "inference", PLATFORM / "app" / "evaluation")


def _call_lines(source: str) -> list[int]:
    """Line numbers of every call to something named `decide_on` (`decide_on(...)` or `x.decide_on(...)`)."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            f = node.func
            if (isinstance(f, ast.Name) and f.id == "decide_on") or (
                    isinstance(f, ast.Attribute) and f.attr == "decide_on"):
                lines.append(node.lineno)
    return lines


def _offenders(roots: list[Path], allowed: tuple[Path, ...]) -> list[str]:
    out = []
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            if ".venv" in path.parts or any(path.resolve().is_relative_to(a) for a in allowed):
                continue
            out.extend(f"{path.name}:{n}" for n in _call_lines(path.read_text(encoding="utf-8")))
    return out


def test_decide_on_only_in_inference_and_benchmark():
    roots = [PLATFORM / name for name in ("modules", "app", "kernel", "scripts") if (PLATFORM / name).exists()]
    assert _offenders(roots, ALLOWED) == []


def test_guard_sees_an_injected_call(tmp_path):
    (tmp_path / "attr.py").write_text("from modules.inference import contract\nx = contract.decide_on(r, 'm')\n")
    (tmp_path / "name.py").write_text("from modules.inference.contract import decide_on\ny = decide_on(r, 'm')\n")
    (tmp_path / "clean.py").write_text("from modules.inference.contract import decide\nz = decide(r)\n")
    assert _offenders([tmp_path], ()) == ["attr.py:2", "name.py:2"]
    assert _offenders([tmp_path], (tmp_path,)) == []  # an allowed folder is skipped
