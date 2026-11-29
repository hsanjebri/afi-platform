"""Rule P2: the package imports neither a model path nor an HTTP client."""
import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
FORBIDDEN = ("modules.inference", "modules.agent", "requests", "httpx", "aiohttp", "urllib3", "openai", "anthropic",
             "langchain", "langgraph", "ollama")


def _imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
            yield from (f"{node.module}.{a.name}" for a in node.names)


def test_package_imports_no_model_path():
    files = [p for p in PACKAGE.rglob("*.py") if "tests" not in p.parts]
    assert any(p.name == "service.py" for p in files)
    for path in files:
        for name in _imports(path):
            for bad in FORBIDDEN:
                assert not (name == bad or name.startswith(bad + ".")), f"{path.name} imports {name}"
