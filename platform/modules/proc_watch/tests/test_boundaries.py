"""What the watch may import and which hosts its tests may name. The module touches the legal corpus, the rules
and the event bus through no door: only the audit, inference, guards and grounding contracts and the kernel."""
import ast
import re
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[1]          # modules/proc_watch
PLATFORM_DIR = MODULE_DIR.parents[1]                      # platform/
FORBIDDEN_ALWAYS = ("kernel.events", "modules.proc_legal", "modules.proc_rules")
CONTRACT_PACKAGES = ("modules.audit", "modules.inference", "modules.guards", "modules.grounding")
RESERVED_SUFFIXES = (".invalid", ".example", ".test", ".localhost")
RESERVED_HOSTS = {"localhost", "127.0.0.1", "example.com", "example.net", "example.org"}


def imported_names(source: str) -> set[str]:
    """Every dotted name a source imports; `from a import b` counts as `a` and `a.b`."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def import_violations(source: str) -> list[str]:
    bad = []
    for name in sorted(imported_names(source)):
        if name.startswith("."):
            continue
        if any(name == f or name.startswith(f + ".") for f in FORBIDDEN_ALWAYS):
            bad.append(name)
        elif name.startswith("modules.") and not (
                name == "modules" or name.startswith("modules.proc_watch")
                or any(name == pkg or name.startswith(pkg + ".contract") for pkg in CONTRACT_PACKAGES)):
            bad.append(name)
    return bad


def python_files():
    return sorted(p for p in MODULE_DIR.rglob("*.py") if "__pycache__" not in p.parts)


def test_watch_imports_only_its_allowed_contracts():
    files = python_files()
    assert len(files) > 8
    found = {str(p.relative_to(MODULE_DIR)): import_violations(p.read_text(encoding="utf-8")) for p in files}
    assert {k: v for k, v in found.items() if v} == {}


def test_import_scan_catches_forbidden_doors():
    for source in ("from modules.proc_legal import service", "import modules.proc_rules.contract",
                   "from modules.inference import service", "import modules.inference.adapters.fake",
                   "from modules.guards.untrusted import wrap", "from modules.grounding import reply",
                   "from modules.proc_legal.contract import z",
                   "from kernel.events import publish", "from modules.audit import service",
                   "from modules.proc_contracts.contract import y"):
        assert import_violations(source), source
    assert import_violations("from modules.audit import contract\nfrom modules.audit.contract import record\n"
                             "from kernel.health import ModuleHealth\nfrom modules.proc_watch.contract import X") == []
    assert import_violations("from modules.inference import contract\n"
                             "from modules.guards.contract import wrap_untrusted\n"
                             "from modules.grounding.contract import source_problems") == []


def test_only_the_service_touches_the_audit_contract():
    users = [p.name for p in python_files()
             if "tests" not in p.parts and any(n.startswith("modules.audit") for n in
                                               imported_names(p.read_text(encoding="utf-8")))]
    assert users == ["service.py"]


def non_test_importers(package: str) -> list[str]:
    return [p.name for p in python_files()
            if "tests" not in p.parts and any(n == package or n.startswith(package + ".") for n in
                                              imported_names(p.read_text(encoding="utf-8")))]


@pytest.mark.parametrize("package", ["modules.inference", "modules.guards", "modules.grounding"])
def test_only_summary_reaches_model_guards_and_grounding(package):
    assert non_test_importers(package) == ["summary.py"]


def test_summary_writes_nothing():
    names = imported_names((MODULE_DIR / "summary.py").read_text(encoding="utf-8"))
    for banned in ("modules.proc_watch.store", "modules.proc_watch.adapters", "modules.audit"):
        assert not any(n == banned or n.startswith(banned + ".") for n in names), banned


def test_module_tests_never_import_inference_or_guards():
    tests = sorted((MODULE_DIR / "tests").glob("*.py"))
    assert any(p.name == "test_summaries.py" for p in tests)
    for path in tests:
        names = imported_names(path.read_text(encoding="utf-8"))
        assert not any(n.startswith(("modules.inference", "modules.guards")) for n in names), path.name


def test_watch_never_publishes_events():
    for path in python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                assert name not in {"publish", "emit", "xadd"}, f"{path.name}: {name}"
        assert "kernel.events" not in imported_names(path.read_text(encoding="utf-8"))


URL = re.compile(r"https?://([^\s/'\"<>\\)\]]+)")


def unreserved_hosts(text: str) -> list[str]:
    bad = []
    for raw in URL.findall(text):
        host = raw.rsplit("@", 1)[-1].split(":", 1)[0].lower().strip(".")
        if "{" in host or "%" in host:   # a placeholder filled from a reserved host at run time
            continue
        if host in RESERVED_HOSTS or host.endswith(RESERVED_SUFFIXES) or not host:
            continue
        bad.append(host)
    return bad


def test_host_scan_catches_a_real_looking_host():
    assert unreserved_hosts("see " + "https://" + "www.gouv.tn/avis") == ["www.gouv.tn"]
    assert unreserved_hosts("https://" + "u:p@portail.invalid:443/x http://127.0.0.1:8080/") == []


def test_watch_tests_name_only_reserved_hosts():
    files = sorted((MODULE_DIR / "tests").rglob("*"))
    files += sorted((PLATFORM_DIR / "app" / "tests").glob("test_*watch*.py"))
    scanned = [p for p in files if p.is_file() and p.suffix in {".py", ".html"}]
    assert any(p.name == "test_boundaries.py" for p in scanned)
    found = {p.name: unreserved_hosts(p.read_text(encoding="utf-8")) for p in scanned}
    assert {k: v for k, v in found.items() if v} == {}
