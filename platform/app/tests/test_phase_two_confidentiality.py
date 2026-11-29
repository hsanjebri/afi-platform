"""The phase 2 response for every role that may read tenders: no money of a single sample contract, in a key, a value,
a string or a log record, and no model call on the way. The proofs run over the real builders (execution, rules,
scheduler, charts) on the conftest synthetic data; only the solver effort is lowered. Every walker has a self-test
with a planted amount, so a walker that matches nothing fails."""
import ast
import importlib
import logging
import re
import sys
import types
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest

from app.access import READ_TENDERS
from app.api import app
from kernel.config import get_settings
from modules.identity.testing import signed_in_client
from modules.insights.contract import RISK_READERS
from modules.proc_execution import contract as execution
from modules.proc_or.contract import ORSettings

ROUTE = "/dashboard/rassed/phase-two"
ROLES = sorted(READ_TENDERS)

# the phase 1 set (kept apart: the phase 1 test file stays as it is)
CONFIDENTIAL_KEYS = {"amount_tnd", "awardee", "object", "estimated_cost_kdt", "amount"}
PER_CONTRACT_MONEY_KEYS = {"amount_excl_vat", "penalty", "uncapped", "cap", "paid", "remaining_to_pay", "formula"}
FORBIDDEN_KEYS = CONFIDENTIAL_KEYS | PER_CONTRACT_MONEY_KEYS
PORTFOLIO_BUDGET_KEYS = {"committed_total", "paid_total", "committed_cum", "paid_cum"}   # allowed (portfolio level)
# every numeric leaf under `penalties` sits under one of these keys: shares, counts, days, heading params
ALLOWED_PENALTY_NUMERIC = {"penalty_pct", "uncapped_pct", "cap_pct", "days_late", "contracts", "late_contracts",
                           "capped_contracts", "not_computable", "capped"}

_NUMBER_RUN = re.compile(r"\d(?:[\d   .,]*\d)?")
_SPACES = re.compile(r"[   ]")


# --- walkers ----------------------------------------------------------------------------------------------------

def all_keys(value) -> set[str]:
    """Every key name found anywhere in a JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in all_keys(v)}
    if isinstance(value, (list, tuple)):
        return {k for v in value for k in all_keys(v)}
    return set()


def _as_decimal(text: str) -> Decimal | None:
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def readings(run: str) -> set[Decimal]:
    """A digit run read both ways: `.` decimal with `,` thousands, and `,` decimal with `.` thousands."""
    squeezed = _SPACES.sub("", run)
    out = set()
    for text in (squeezed.replace(",", ""), squeezed.replace(".", "").replace(",", ".")):
        number = _as_decimal(text)
        if number is not None:
            out.add(number)
    return out


def numeric_leaves(value, key: str | None = None, path: str = ""):
    """(path, key) of every JSON number and every string that parses fully as a Decimal; a list item takes the key of
    its list. Booleans are not numbers."""
    if isinstance(value, dict):
        for name, item in value.items():
            yield from numeric_leaves(item, name, f"{path}.{name}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from numeric_leaves(item, key, f"{path}[{index}]")
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, (int, float, Decimal)):
        yield path, key
    elif isinstance(value, str) and _as_decimal(value.strip()) is not None:
        yield path, key


def outside_allowlist(value, allowed: set[str]) -> list[str]:
    """Paths of numeric leaves whose key is not in the closed allowlist."""
    return [path for path, key in numeric_leaves(value) if key not in allowed]


def money_hits(value, forbidden: set[Decimal], *, exempt: frozenset[str] = frozenset(), skip_ints: bool = False,
               key: str | None = None, path: str = "") -> list[str]:
    """Where a forbidden amount shows: as a number leaf or inside any string, under any formatting. A numeric leaf under
    an `exempt` key is skipped (allowlisted shares); `skip_ints` skips JSON integers (counts)."""
    if isinstance(value, dict):
        return [hit for name, item in value.items()
                for hit in money_hits(item, forbidden, exempt=exempt, skip_ints=skip_ints, key=name,
                                      path=f"{path}.{name}")]
    if isinstance(value, (list, tuple)):
        return [hit for index, item in enumerate(value)
                for hit in money_hits(item, forbidden, exempt=exempt, skip_ints=skip_ints, key=key,
                                      path=f"{path}[{index}]")]
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float, Decimal)):
        if key in exempt or (skip_ints and isinstance(value, int)):
            return []
        return [path] if Decimal(str(value)) in forbidden else []
    text = str(value)
    if key in exempt and _as_decimal(text.strip()) is not None:
        return []
    return [path] if any(readings(run) & forbidden for run in _NUMBER_RUN.findall(text)) else []


def log_hits(records, forbidden: set[Decimal]) -> list[str]:
    """Records whose message, raw message or arguments carry a forbidden amount."""
    out = []
    for record in records:
        args = record.args if isinstance(record.args, (tuple, list)) else tuple((record.args or {}).values())
        if money_hits([record.getMessage(), str(record.msg), [str(arg) for arg in args]], forbidden):
            out.append(record.getMessage())
    return out


def non_zero(*figures) -> set[Decimal]:
    return {Decimal(str(figure)) for figure in figures if Decimal(str(figure)) != 0}


def forbidden_amounts(day: date) -> tuple[set[Decimal], set[Decimal]]:
    """(contract values, payments, penalties, uncapped, caps), and (penalties, uncapped, caps): non-zero figures read from
    proc_execution now, so no amount is written in this file."""
    penalty_only: set[Decimal] = set()
    for line in execution.penalty_lines(day):
        penalty_only |= non_zero(line.penalty, line.uncapped, line.cap)
    everything = set(penalty_only)
    for contract in execution.list_contracts():
        everything |= non_zero(contract.amount_excl_vat, *(p.amount_excl_vat for p in contract.payments))
    assert penalty_only, "the sample contracts must carry a non-zero penalty for this proof to mean anything"
    return everything, penalty_only


def split_penalties(body: dict) -> tuple[dict, dict]:
    return body["penalties"], {name: part for name, part in body.items() if name != "penalties"}


# --- the model spy and the import scan ----------------------------------------------------------------------------

def model_spy(monkeypatch) -> list[str]:
    """Replace, in every loaded module, each public inference function (by identity, so a by-name import is caught too)
    with a recorder that records the call and raises."""
    from modules.inference import contract as inference_contract
    inference_service = importlib.import_module("modules.inference.service")     # not a contract: loaded by name
    originals = {}
    for module in (inference_contract, inference_service):
        for name, obj in vars(module).items():
            if isinstance(obj, types.FunctionType) and not name.startswith("_") and obj.__module__ == module.__name__:
                originals[id(obj)] = f"{module.__name__}.{name}"
    assert originals
    calls: list[str] = []

    def recorder(label):
        def record(*args, **kwargs):
            calls.append(label)
            raise AssertionError(f"model call {label}")
        return record

    for module in list(sys.modules.values()):
        for name, obj in list(getattr(module, "__dict__", {}).items()):
            if id(obj) in originals and isinstance(obj, types.FunctionType):
                monkeypatch.setattr(module, name, recorder(originals[id(obj)]))
    return calls


MODEL_MODULES = ("inference", "agent", "proc_assistant", "retrieval", "voice", "language")
MODULES_DIR = Path(__file__).resolve().parents[2] / "modules"
SCANNED = [*(MODULES_DIR / name for name in ("proc_or", "proc_execution", "proc_drafts", "proc_rules")),
           MODULES_DIR / "insights" / "dashboard_phase2.py", MODULES_DIR / "insights" / "contract.py"]


def model_imports(source: str) -> list[str]:
    """Every import of a model module, anywhere in the tree (function bodies included)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            names = [base] + [f"{base}.{alias.name}" for alias in node.names]
        else:
            continue
        found += [name for name in names if any(
            name == f"modules.{m}" or name.startswith(f"modules.{m}.") for m in MODEL_MODULES)]
    return found


def path_sources() -> list[Path]:
    files = []
    for target in SCANNED:
        files += sorted(target.rglob("*.py")) if target.is_dir() else [target]
    return [f for f in files if "tests" not in f.relative_to(MODULES_DIR).parts and not f.name.startswith("test_")]


# --- fixtures ---------------------------------------------------------------------------------------------------

@pytest.fixture
def real(monkeypatch):
    """The real builders: only the solver effort is lowered. Yields the day the route will use."""
    monkeypatch.setattr("modules.insights.dashboard_phase2.OR_SETTINGS", ORSettings(n_runs=200, solver_time_limit_s=2.0))
    return get_settings().today()


def fetch(monkeypatch, role: str) -> dict:
    client, _ = signed_in_client(app, monkeypatch, [role])
    response = client.get(ROUTE)
    assert response.status_code == 200, response.text
    return response.json()


# --- the self-tests of the walkers --------------------------------------------------------------------------------

def test_walkers_flag_planted_money():
    forbidden = {Decimal("9000")}
    assert money_hits({"a": [{"b": "retard: 9 000,000 TND"}]}, forbidden) == [".a[0].b"]
    assert money_hits({"a": "9 000,00", "b": "9 000.5 TND, 9.000 TND", "c": "9000"}, forbidden) == [".a", ".b", ".c"]
    assert money_hits({"a": Decimal("9000.000")}, forbidden) == [".a"]
    assert money_hits({"a": 9000, "b": 9000.0}, forbidden) == [".a", ".b"]
    assert money_hits({"a": 9000}, forbidden, skip_ints=True) == []
    assert money_hits({"penalty_pct": "9000"}, forbidden, exempt=frozenset({"penalty_pct"})) == []
    assert money_hits({"flags": "retard 9000"}, forbidden, exempt=frozenset({"penalty_pct"})) == [".flags"]
    assert all_keys({"a": [{"penalty": 1}], "b": {"cap": 2}}) & FORBIDDEN_KEYS == {"penalty", "cap"}
    assert outside_allowlist({"penalties": {"bars": [{"penalty_pct": "5.00", "penalty": "9000.000"}], "extra": 3}},
                             ALLOWED_PENALTY_NUMERIC) == [".penalties.bars[0].penalty", ".penalties.extra"]
    assert outside_allowlist({"bars": [{"penalty_pct": "5.00", "days_late": 4, "capped": True, "ref": "S-01"}]},
                             ALLOWED_PENALTY_NUMERIC) == []
    planted = types.SimpleNamespace(args=("9 000,000",), msg="retard %s TND", getMessage=lambda: "retard 9 000,000 TND")
    assert log_hits([planted], forbidden) == ["retard 9 000,000 TND"]


def test_zero_figures_are_never_forbidden():
    assert non_zero("0", "0.000", Decimal("0"), "12.5") == {Decimal("12.5")}
    body = {"penalties": {"bars": [{"ref": "S-01", "state": "on_time", "days_late": 0, "penalty_pct": "0.00",
                                    "uncapped_pct": "0.00", "cap_pct": "5.00", "capped": False, "flags": []}],
                          "contracts": 1, "late_contracts": 0, "capped_contracts": 0, "not_computable": 0},
            "zones": {"lots": 0, "signed": 0, "unlocated": 0}}
    penalties, rest = split_penalties(body)
    assert outside_allowlist(penalties, ALLOWED_PENALTY_NUMERIC) == []
    forbidden = {Decimal("9000")}
    assert money_hits(penalties, forbidden, exempt=frozenset(ALLOWED_PENALTY_NUMERIC)) == []
    assert money_hits(rest, forbidden, skip_ints=True) == []


def test_the_model_spy_records_a_by_name_import(monkeypatch):
    from modules.inference.contract import generate    # noqa: F401  # imported by name before the spy is installed
    holder = types.ModuleType("spy_probe")
    holder.generate = generate
    monkeypatch.setitem(sys.modules, "spy_probe", holder)
    calls = model_spy(monkeypatch)
    with pytest.raises(AssertionError):
        holder.generate(None)
    assert calls == ["modules.inference.contract.generate"]


def test_the_import_scan_flags_planted_model_imports():
    source = ("import modules.inference.service\nfrom modules.agent import graph\nfrom modules import voice\n"
              "def f():\n    from modules.retrieval.contract import search\n    import modules.language\n")
    assert sorted(model_imports(source)) == sorted([
        "modules.inference.service", "modules.agent", "modules.agent.graph", "modules.voice", "modules.retrieval.contract",
        "modules.retrieval.contract.search", "modules.language"])
    assert model_imports("from modules.proc_rules import contract\nimport json\n") == []
    assert path_sources()


# --- the proofs --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role", ROLES)
def test_no_money_key_for_any_role(role, real, monkeypatch):
    body = fetch(monkeypatch, role)
    keys = all_keys(body)
    assert keys & FORBIDDEN_KEYS == set()
    assert "total" not in all_keys(body["penalties"])
    assert PORTFOLIO_BUDGET_KEYS <= all_keys(body["budget"])             # the portfolio lines stay, as ruled
    assert (body["committee_load_status"] == "restricted") is (role not in RISK_READERS)


@pytest.mark.parametrize("role", ROLES)
def test_penalty_numbers_are_only_allowlisted_shares_and_counts(role, real, monkeypatch):
    body = fetch(monkeypatch, role)
    assert isinstance(body["budget"]["committed_total"], str)            # Decimals serialize as strings, so money cannot
    assert body["penalties"]["bars"]                                      # hide as a JSON integer
    assert outside_allowlist(body["penalties"], ALLOWED_PENALTY_NUMERIC) == []


@pytest.mark.parametrize("role", ROLES)
def test_no_contract_money_in_any_value_or_string(role, real, monkeypatch):
    everything, penalty_only = forbidden_amounts(real)
    body = fetch(monkeypatch, role)
    penalties, rest = split_penalties(body)
    assert money_hits(penalties, everything, exempt=frozenset(ALLOWED_PENALTY_NUMERIC)) == []
    assert money_hits(rest, penalty_only, skip_ints=True) == []


@pytest.mark.parametrize("role", ROLES)
def test_building_phase_two_logs_no_money(role, real, monkeypatch, caplog):
    everything, _ = forbidden_amounts(real)
    probe_name = "modules.insights.probe"
    import modules.insights.dashboard_phase2 as builders
    real_load = builders.load_committee

    def load_and_log(*args, **kwargs):
        # the plant is emitted from inside the request, so the capture is proven to work during the build
        logging.getLogger(probe_name).debug("retard %s TND", f"{max(everything):,}".replace(",", " "))
        return real_load(*args, **kwargs)

    monkeypatch.setattr(builders, "load_committee", load_and_log)
    with caplog.at_level(logging.DEBUG):
        body = fetch(monkeypatch, role)
    probe = [record for record in caplog.records if record.name == probe_name]
    assert len(probe) == 1 and log_hits(probe, everything)              # captured during the request, and flagged
    totals = non_zero(body["budget"]["committed_total"], body["budget"]["paid_total"])
    assert log_hits([r for r in caplog.records if r.name != probe_name], everything | totals) == []


def test_phase_two_with_real_builders_never_calls_a_model(real, monkeypatch):
    calls = model_spy(monkeypatch)
    body = fetch(monkeypatch, "director_general")      # a risk reader: the real scheduler runs
    assert calls == []
    assert body["committee_load_status"] == "computed"       # the scheduler really ran, under the spy


def test_path_modules_do_not_import_a_model_module():
    offenders = {str(path.relative_to(MODULES_DIR)): hits for path in path_sources()
                 if (hits := model_imports(path.read_text(encoding="utf-8")))}
    assert offenders == {}
