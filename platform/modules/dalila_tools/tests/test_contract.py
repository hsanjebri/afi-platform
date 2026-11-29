import ast
import inspect
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from modules.agent.contract import AgentSpec, Route, ToolSpec
from modules.dalila_tools import catalogue, contract, proximity, ranking, search, service, sheets
from modules.dalila_tools import models as m
from modules.dalila_tools.tests.test_models import ROUTE_DESCRIPTIONS, TOOLS as EXPECTED

MODULE_DIR = Path(contract.__file__).parent
IMPLEMENTATIONS = {
    "search_lots": (search, "search_lots"), "group_lots": (search, "group_lots"),
    "zone_proximity": (proximity, "zone_proximity"), "lot_proximity": (proximity, "lot_proximity"),
    "rank_lots": (ranking, "rank_lots"), "zone_sheet": (sheets, "zone_sheet"), "lot_sheet": (sheets, "lot_sheet"),
    "check_incentives": (catalogue, "check_incentives"), "qualify_project": (catalogue, "qualify_project"),
}
VALID = {
    "search_lots": dict(zone_code=1, limit=5), "group_lots": dict(by="zone", state_code=2),
    "zone_proximity": dict(zone_code=1, kind="port"), "lot_proximity": dict(lot_id=3, kind="station"),
    "rank_lots": dict(zone_code=1, requested_area=500, top=2), "zone_sheet": dict(zone_code=1),
    "lot_sheet": dict(lot_id=3),
    "check_incentives": dict(sector="x", investment_amount=Decimal("10"), direct_jobs=4, area_needed=9, zone_code=1),
    "qualify_project": dict(sector="x", direct_jobs=4),
}


def _by_name():
    return {t.name: t for t in contract.TOOLS}


def test_tool_names_and_count():
    names = [t.name for t in contract.TOOLS]
    assert len(contract.TOOLS) == 9 and len(set(names)) == 9
    assert set(names) == set(EXPECTED)
    for tool in contract.TOOLS:
        assert (tool.input_model, tool.output_model) == EXPECTED[tool.name]
        assert tool.func.__name__ == tool.name


def test_tool_descriptor_calls_are_traced(monkeypatch):
    from kernel.telemetry.testing import captured_telemetry
    monkeypatch.setattr(search, "search_lots", lambda query: "answer")
    tool = _by_name()["search_lots"]
    with captured_telemetry() as captured:
        assert tool.func(zone_code=1) == "answer"
    assert "dalila_tools.search_lots" in [span.name for span in captured.spans()]


def test_every_tool_fits_the_agent_tool_spec():
    for tool in contract.TOOLS:
        ToolSpec(name=tool.name, description=tool.description, input_model=tool.input_model,
                 output_model=tool.output_model, func=tool.func, level=m.TOOL_LEVEL)
        parameters = inspect.signature(tool.func).parameters
        assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in parameters.values()), tool.name
        assert list(parameters) and set(parameters) == set(tool.input_model.model_fields), tool.name
        for name, field in tool.input_model.model_fields.items():
            assert (parameters[name].default is inspect.Parameter.empty) == field.is_required(), (tool.name, name)


def test_all_tools_register_in_one_agent_spec():
    tools = [ToolSpec(name=t.name, description=t.description, input_model=t.input_model,
                      output_model=t.output_model, func=t.func, level=m.TOOL_LEVEL) for t in contract.TOOLS]
    spec = AgentSpec(
        name="dalila_tools_real", route_task="dalila.tools_route", bind_task="dalila.tools_bind",
        draft_task="dalila.tools_draft",
        routes=[Route(name=t.name, description=ROUTE_DESCRIPTIONS[t.name], tools=[t.name]) for t in contract.TOOLS],
        tools=tools, system_prompt="Tu réponds avec les outils de données.",
    )
    assert [t.name for t in spec.tools] == [t.name for t in contract.TOOLS] and len(spec.routes) == 9


@pytest.mark.parametrize("name", list(IMPLEMENTATIONS))
def test_contract_function_builds_its_input_model_and_calls_its_tool(name, monkeypatch):
    seen = []
    module, attribute = IMPLEMENTATIONS[name]
    monkeypatch.setattr(module, attribute, lambda query: seen.append(query) or "answer")
    assert getattr(contract, name)(**VALID[name]) == "answer"
    assert len(seen) == 1
    assert seen[0] == _by_name()[name].input_model(**VALID[name])
    assert isinstance(seen[0], _by_name()[name].input_model)


# every parameter of every wrapper set, each to a distinct valid value
FULL = {
    "search_lots": dict(zone_code=11, governorate_id=12, state_code=13, nature_code=14, step_code=15, min_area=16,
                        max_area=17, limit=18),
    "group_lots": dict(by="nature_code", zone_code=21, governorate_id=22, state_code=23, nature_code=24, step_code=25,
                       min_area=26, max_area=27),
    "zone_proximity": dict(zone_code=31, kind="airport"), "lot_proximity": dict(lot_id=32, kind="port"),
    "rank_lots": dict(zone_code=41, governorate_id=42, state_code=43, nature_code=44, min_area=45, max_area=46,
                      requested_area=47, top=48),
    "zone_sheet": dict(zone_code=51), "lot_sheet": dict(lot_id=52),
    "check_incentives": dict(sector="textile", investment_amount=Decimal("61.5"), direct_jobs=62, area_needed=63,
                             zone_code=64),
    "qualify_project": dict(sector="food", investment_amount=Decimal("71.5"), direct_jobs=72, area_needed=73,
                            zone_code=74),
}


@pytest.mark.parametrize("name", list(IMPLEMENTATIONS))
def test_every_argument_reaches_the_tool(name, monkeypatch):
    model = _by_name()[name].input_model
    assert set(FULL[name]) == set(model.model_fields)  # the case covers every parameter
    assert len(set(map(repr, FULL[name].values()))) == len(FULL[name])  # all distinct
    seen = []
    module, attribute = IMPLEMENTATIONS[name]
    monkeypatch.setattr(module, attribute, lambda query: seen.append(query) or "answer")
    assert getattr(contract, name)(**FULL[name]) == "answer"
    assert seen == [model(**FULL[name])]


@pytest.mark.parametrize("name", list(IMPLEMENTATIONS))
def test_positional_arguments_are_refused(name):
    with pytest.raises(TypeError):
        getattr(contract, name)(1)


class _NoRead:
    def __getattr__(self, name):
        raise AssertionError(f"a read happened: {name}")


@pytest.mark.parametrize("name, kwargs", [
    ("zone_proximity", dict(zone_code=1, kind="harbour")),
    ("lot_proximity", dict(lot_id=1, kind="harbour")),
    ("group_lots", dict(by="holder")),
    ("search_lots", dict(limit=0)),
    ("rank_lots", dict(top=0)),
    ("rank_lots", dict(requested_area=0)),
    ("zone_sheet", dict(zone_code="abc")),
    ("lot_sheet", dict()),
])
def test_contract_function_validates_arguments(name, kwargs):
    with service.use_reads(_NoRead()):
        with pytest.raises((ValidationError, TypeError)) as error:
            getattr(contract, name)(**kwargs)
    assert not isinstance(error.value, AssertionError)
    if name != "lot_sheet":
        assert isinstance(error.value, ValidationError)


def test_unknown_argument_is_refused():
    with pytest.raises(TypeError):
        contract.search_lots(holder="x")


def test_no_model_or_network_import():
    forbidden = ("modules.inference", "modules.agent", "httpx", "requests", "urllib.request", "socket")
    checked = 0
    for path in sorted(MODULE_DIR.rglob("*.py")):
        if "tests" in path.relative_to(MODULE_DIR).parts or "__pycache__" in path.parts:
            continue
        checked += 1
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
            for name in names:
                assert not any(name == f or name.startswith(f + ".") for f in forbidden), (path.name, name)
    assert checked >= 10


def test_the_import_check_bites():
    tree = ast.parse("from modules.inference.contract import embed")
    node = tree.body[0]
    assert node.module == "modules.inference.contract"
    assert any(node.module.startswith(f) for f in ("modules.inference",))
