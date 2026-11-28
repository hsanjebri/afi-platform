"""The tests-only reset of the memory drafts store: it empties, it refuses on the database, it is on the contract,
and an AST scan proves no production code references it."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from kernel.config import get_settings
from modules.proc_drafts import contract as drafts

NAME = "reset_memory_store_for_tests"
PLATFORM = Path(__file__).parents[3]
SERVICE = "modules/proc_drafts/service.py"
CONTRACT = "modules/proc_drafts/contract.py"

OFFICER = drafts.Actor(id="u-officer", name="Responsable achats")


def reminder_fields() -> dict:
    return {"tender_label": "AO 12", "milestone_label": "J120 (fin de validité des offres)", "due": "2026-12-05",
            "days_left": 7, "level_label": "rappel", "rule_kind": "contractuel",
            "source": "Tracking sheet: opening + 1 + 120 days", "recipient": "Service des marchés",
            "subject": "Relance : AO 12", "extra_paragraph": ""}


def use_store(monkeypatch, name: str) -> None:
    monkeypatch.setenv("DRAFTS_STORE", name)
    get_settings.cache_clear()


def make_draft(target: str) -> drafts.Draft:
    return drafts.create_draft("reminder_letter", target, "Relance (exemple)", reminder_fields())


@pytest.fixture(autouse=True)
def clean_store(monkeypatch):
    use_store(monkeypatch, "memory")
    drafts.reset_memory_store_for_tests()
    yield
    use_store(monkeypatch, "memory")
    drafts.reset_memory_store_for_tests()
    get_settings.cache_clear()


# ---- behaviour ---------------------------------------------------------------------------------

def test_reset_empties_the_memory_store():
    first = make_draft("alert:1")
    second = make_draft("alert:2")
    drafts.discard_draft(second.id, OFFICER)
    assert len(drafts.get_draft(second.id).history) == 2

    drafts.reset_memory_store_for_tests()

    assert drafts.list_drafts() == []
    assert drafts.get_draft(first.id) is None
    assert drafts.get_draft(second.id) is None
    fresh = make_draft("alert:3")
    assert fresh.id == 1
    assert [e.action for e in drafts.get_draft(fresh.id).history] == ["created"]


def test_reset_on_an_empty_store_is_harmless():
    drafts.reset_memory_store_for_tests()
    drafts.reset_memory_store_for_tests()
    assert drafts.list_drafts() == []


def test_reset_refuses_on_the_database_store(monkeypatch):
    from modules.proc_drafts.adapters import sql as sql_adapter

    kept = make_draft("alert:1")
    built: list[bool] = []

    class Spy:
        def __init__(self, *args, **kwargs):
            built.append(True)

    monkeypatch.setattr(sql_adapter, "SqlDraftStore", Spy)
    use_store(monkeypatch, "db")
    with pytest.raises(drafts.DraftStoreResetRefused) as refused:
        drafts.reset_memory_store_for_tests()
    assert isinstance(refused.value, drafts.DraftError)
    assert built == []

    use_store(monkeypatch, "memory")
    found = drafts.get_draft(kept.id)
    assert found is not None and found.draft.target == "alert:1"


def test_reset_and_its_error_are_on_the_contract(monkeypatch):
    assert callable(drafts.reset_memory_store_for_tests)
    assert issubclass(drafts.DraftStoreResetRefused, drafts.DraftError)
    use_store(monkeypatch, "db")
    with pytest.raises(drafts.DraftStoreResetRefused) as refused:
        drafts.reset_memory_store_for_tests()
    message = str(refused.value)
    assert message.strip() and "://" not in message


# ---- the scan: nothing outside tests references the reset ---------------------------------------

def references(tree: ast.AST) -> list[ast.AST]:
    """Every node that refers to the reset: an import (alias node), an attribute, a bare name, a getattr or
    hasattr with the name as a string, or a def of that name."""
    found: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found += [a for a in node.names if NAME in (a.name, a.asname)]
        elif isinstance(node, ast.Import):
            found += [a for a in node.names if a.name.split(".")[-1] == NAME or a.asname == NAME]
        elif isinstance(node, ast.Attribute) and node.attr == NAME:
            found.append(node)
        elif isinstance(node, ast.Name) and node.id == NAME:
            found.append(node)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr")
              and any(isinstance(a, ast.Constant) and a.value == NAME for a in node.args)):
            found.append(node)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == NAME:
            found.append(node)
    return found


def module_level_def(tree: ast.Module) -> ast.FunctionDef | None:
    return next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == NAME), None)


def findings(rel: str, source: str) -> list[str]:
    tree = ast.parse(source)
    allowed: list[ast.AST] = []
    if rel in (SERVICE, CONTRACT):
        definition = module_level_def(tree)
        if definition is not None:
            allowed.append(definition)
            if rel == CONTRACT:
                inside = (n for n in ast.walk(definition) if n is not definition)
                delegate = next((n for n in inside if isinstance(n, ast.Attribute) and n.attr == NAME
                                 and isinstance(n.value, ast.Name) and n.value.id == "service"), None)
                if delegate is not None:
                    allowed.append(delegate)
    return [f"{rel}:{n.lineno} {type(n).__name__}" for n in references(tree)
            if not any(n is a for a in allowed)]


@pytest.mark.parametrize("source", [
    f"from modules.proc_drafts.contract import {NAME}\n",
    f"from modules.proc_drafts.contract import {NAME} as r\n",
    f"from x import other as {NAME}\n",
    f"import a.b.{NAME}\n",
    f"from modules.proc_drafts import contract as d\nd.{NAME}()\n",
    f"from modules.proc_drafts import contract as d\nf = d.{NAME}\n",
    f"getattr(d, \"{NAME}\")()\n",
    f"hasattr(d, \"{NAME}\")\n",
    f"{NAME}()\n",
    f"def {NAME}(): pass\n",
    f"async def {NAME}(): pass\n",
])
def test_the_scan_flags_every_reference_form(source):
    assert findings("modules/x/y.py", source) != []


@pytest.mark.parametrize("source", [
    f"x = \"{NAME}\"\n",
    f"# {NAME}\ny = 1\n",
    "_reset_memory_store()\n",
    "reset_memory_store_for_testsuite()\n",
])
def test_the_scan_leaves_innocent_sources_alone(source):
    assert findings("modules/x/y.py", source) == []


def read(rel: str) -> str:
    return (PLATFORM / rel).read_text(encoding="utf-8")


def test_the_allowed_definitions_on_the_real_files_are_not_flagged():
    for rel in (SERVICE, CONTRACT):
        source = read(rel)
        assert findings(rel, source) == []
        assert findings("modules/x/y.py", source) != []


def test_a_call_inside_service_health_is_flagged():
    header = "def health(store: DraftStore | None = None) -> ModuleHealth:"
    source = read(SERVICE)
    assert source.count(header) == 1
    mutated = source.replace(header, f"{header}\n    {NAME}()")
    assert findings(SERVICE, mutated) != []


def test_a_second_reference_in_the_contract_is_flagged():
    source = read(CONTRACT)
    extra = f"\n\n\ndef health_too():\n    from modules.proc_drafts import service\n    service.{NAME}()\n"
    one = source.rstrip("\n") + extra
    assert findings(CONTRACT, one) != []

    wrapper = module_level_def(ast.parse(source))
    lines = source.splitlines()
    lines.insert(wrapper.end_lineno, f"    service.{NAME}()")
    two = "\n".join(lines) + "\n"
    assert findings(CONTRACT, two) != []


def test_reset_is_called_only_from_tests():
    scanned: set[str] = set()
    offenders: list[str] = []
    for path in sorted(PLATFORM.rglob("*.py")):
        rel = path.relative_to(PLATFORM)
        if any(part in ("tests", ".venv", "node_modules", "__pycache__") for part in rel.parts):
            continue
        if path.name == "conftest.py":
            continue
        scanned.add(rel.as_posix())
        offenders += findings(rel.as_posix(), path.read_text(encoding="utf-8"))
    assert offenders == []
    assert {"app/api.py", SERVICE, CONTRACT} <= scanned
