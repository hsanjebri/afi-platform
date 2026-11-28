import inspect
import types
import typing
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from modules.agent.contract import MAX_DECIDED_PARAMS, AgentSpec, Route, ToolSpec
from modules.dalila_data.contract import EXPOSED_TABLES, GeoPoint
from modules.dalila_tools import contract
from modules.dalila_tools import models as m

TOOLS = {
    "search_lots": (m.LotSearchInput, m.LotSearchResult),
    "group_lots": (m.LotGroupInput, m.LotGrouping),
    "zone_proximity": (m.ZoneProximityInput, m.ProximityResult),
    "lot_proximity": (m.LotProximityInput, m.ProximityResult),
    "rank_lots": (m.RankingInput, m.RankingResult),
    "zone_sheet": (m.ZoneSheetInput, m.ZoneSheet),
    "lot_sheet": (m.LotSheetInput, m.LotSheet),
    "check_incentives": (m.ProjectProfileInput, m.CatalogueResult),
    "qualify_project": (m.ProjectProfileInput, m.CatalogueResult),
}
ROUTE_DESCRIPTIONS = {
    "search_lots": "Chercher des lots selon des filtres",
    "group_lots": "Regrouper des lots par zone ou par code",
    "zone_proximity": "Distances d'une zone aux ports, aéroports et gares",
    "lot_proximity": "Distances d'un lot aux ports, aéroports et gares",
    "rank_lots": "Classer des lots pour un projet",
    "zone_sheet": "Fiche complète d'une zone",
    "lot_sheet": "Fiche complète d'un lot",
    "check_incentives": "Vérifier les incitations d'un projet",
    "qualify_project": "Qualifier un projet",
}
PERSONAL_NAMES = {
    "promoter", "project", "file_ref", "contract_ref", "session_id", "promoteur_id", "question", "answer", "file_name",
}
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _all_models() -> list[type[BaseModel]]:
    return [v for v in vars(m).values() if isinstance(v, type) and issubclass(v, BaseModel) and v.__module__ == m.__name__]


def _nested(annotation) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    found = []
    for arg in typing.get_args(annotation):
        found.extend(_nested(arg))
    return found


def _walk(model: type[BaseModel], seen: set | None = None) -> list[tuple[type[BaseModel], str]]:
    seen = set() if seen is None else seen
    if model in seen:
        return []
    seen.add(model)
    out = []
    for name, info in model.model_fields.items():
        out.append((model, name))
        for sub in _nested(info.annotation):
            out.extend(_walk(sub, seen))
    return out


def _placeholder(model: type[BaseModel]):
    def func(**kwargs):
        raise NotImplementedError

    func.__signature__ = inspect.Signature(
        [inspect.Parameter(n, inspect.Parameter.KEYWORD_ONLY, annotation=i.annotation) for n, i in model.model_fields.items()]
    )
    return func


def _spec(tool_names=None) -> AgentSpec:
    names = list(tool_names or TOOLS)
    tools = [
        ToolSpec(name=n, description=f"Read only tool {n.replace('_', ' ')}.", input_model=TOOLS[n][0],
                 output_model=TOOLS[n][1], func=_placeholder(TOOLS[n][0]), level=m.TOOL_LEVEL)
        for n in names
    ]
    return AgentSpec(
        name="dalila_tools_check", route_task="dalila.tools_route", bind_task="dalila.tools_bind",
        draft_task="dalila.tools_draft",
        routes=[Route(name=n, description=ROUTE_DESCRIPTIONS[n], tools=[n]) for n in names],
        tools=tools, system_prompt="Tu réponds avec les outils de données.",
    )


def test_every_input_fits_the_agent():
    spec = _spec()
    assert [t.name for t in spec.tools] == list(TOOLS)


def test_agent_limit_bites_on_a_ninth_field():
    class TooWide(m.LotSearchInput):
        extra_filter: int | None = None

    wide = ToolSpec(name="wide", description="Too wide.", input_model=TooWide, output_model=m.LotSearchResult,
                    func=_placeholder(TooWide), level=m.TOOL_LEVEL)
    with pytest.raises(ValidationError):
        AgentSpec(name="wide_check", route_task="dalila.tools_route", bind_task="dalila.tools_bind",
                  draft_task="dalila.tools_draft", routes=[Route(name="wide", description="Large", tools=["wide"])],
                  tools=[wide], system_prompt="Tu réponds.")


def test_input_field_budget():
    for name, (inp, _out) in TOOLS.items():
        assert len(inp.model_fields) <= MAX_DECIDED_PARAMS, name
        for field, info in inp.model_fields.items():
            ann = info.annotation
            args = [a for a in typing.get_args(ann) if a is not type(None)]
            base = args[0] if isinstance(ann, types.UnionType) and len(args) == 1 else ann
            assert base in (int, Decimal, str), (name, field)
            assert not any(ch.isdigit() for ch in field)
    assert len(m.LotSearchInput.model_fields) == 8
    assert len(m.LotGroupInput.model_fields) == 8
    assert len(m.RankingInput.model_fields) == 8


def test_no_digit_in_output_field_names():
    for _inp, out in TOOLS.values():
        for model, name in _walk(out):
            assert not any(ch.isdigit() for ch in name), (model.__name__, name)


def test_no_personal_field_in_any_result():
    for _inp, out in TOOLS.values():
        for model, name in _walk(out):
            assert name not in PERSONAL_NAMES, (model.__name__, name)


def test_models_are_frozen_and_refuse_unknown_fields():
    ref = m.RowRef(table="lots", column="lot_id", value="1")
    with pytest.raises(ValidationError):
        ref.value = "2"
    with pytest.raises(ValidationError):
        m.RowRef(table="lots", column="lot_id", value="1", other="x")
    for model in _all_models():
        if model.__name__ == "_Model":
            continue
        assert model.model_config.get("frozen") is True, model.__name__
        assert model.model_config.get("extra") == "forbid", model.__name__
    with pytest.raises(ValidationError):
        m.ZoneSheetInput(zone_code=1, unknown=2)


@pytest.mark.parametrize("build", [
    lambda: m.ZoneProximityInput(zone_code=1, kind="harbour"),
    lambda: m.LotProximityInput(lot_id=1, kind="harbour"),
    lambda: m.LotGroupInput(by="region"),
    lambda: m.RankingInput(top=0),
    lambda: m.LotSearchInput(limit=0),
    lambda: m.RankingInput(requested_area=0),
    lambda: m.RankingInput(requested_area=-5),
])
def test_input_validation(build):
    with pytest.raises(ValidationError):
        build()


def test_input_validation_accepts_boundaries():
    assert m.ZoneProximityInput(zone_code=1).kind is None
    assert m.LotProximityInput(lot_id=1, kind="station").kind == "station"
    assert m.LotGroupInput(by="zone").by == "zone"
    assert m.RankingInput(top=1, requested_area=1).top == 1
    assert m.LotSearchInput(limit=1).limit == 1


def _number_fields():
    for name, (inp, _out) in TOOLS.items():
        for field, info in inp.model_fields.items():
            args = [a for a in typing.get_args(info.annotation) if a is not type(None)]
            base = args[0] if isinstance(info.annotation, types.UnionType) and len(args) == 1 else info.annotation
            if base in (int, Decimal):
                yield name, inp, field, base


def test_every_number_input_refuses_a_string_and_a_boolean():
    seen = 0
    for name, inp, field, base in _number_fields():
        required = {f: "zone" if f == "by" else 1 for f, i in inp.model_fields.items() if i.is_required() and f != field}
        good = Decimal("1") if base is Decimal else 1
        inp(**required, **{field: good})
        for bad in (True, "012", "1"):
            with pytest.raises(ValidationError):
                inp(**required, **{field: bad})
        seen += 1
    assert seen >= 20


def test_zone_code_refuses_a_string_and_a_boolean():
    for bad in ("012", True):
        with pytest.raises(ValidationError):
            m.ZoneProximityInput(zone_code=bad)
    assert m.ZoneProximityInput(zone_code=12).zone_code == 12


def test_tool_level_is_internal():
    assert m.TOOL_LEVEL == "internal"


def _ref(i: int = 1) -> m.RowRef:
    return m.RowRef(table="lots", column="lot_id", value=str(i))


def _agg(count: int = 0) -> m.AggregateRef:
    return m.AggregateRef(table="lots", filter="zone_code = 1", count=count)


def test_count_source_needs_exactly_one():
    with pytest.raises(ValidationError):
        m.CountSource()
    with pytest.raises(ValidationError):
        m.CountSource(rows=[_ref()], aggregate=_agg(1))
    assert m.CountSource(rows=[_ref()]).aggregate is None
    assert m.CountSource(aggregate=_agg(0)).rows == []


def test_count_source_rows_bounded():
    assert len(m.CountSource(rows=[_ref(i) for i in range(m.MAX_LISTED_ROWS)]).rows) == 50
    with pytest.raises(ValidationError):
        m.CountSource(rows=[_ref(i) for i in range(m.MAX_LISTED_ROWS + 1)])
    assert m.CountSource(aggregate=_agg(51)).aggregate.count == 51


def _part(weight) -> m.ScorePart:
    return m.ScorePart(criterion="port", status="scored", raw_value=Decimal("10"), distance_method="as_recorded",
                       sub_score=Decimal("0.5"), weight=weight, contribution=Decimal("0.1"))


def test_weight_decimal_places():
    assert _part(Decimal("0.2000")).weight == Decimal("0.2000")
    assert _part(Decimal("0")).weight == 0
    with pytest.raises(ValidationError):
        _part(Decimal("0.20001"))
    with pytest.raises(ValidationError):
        _part(Decimal("0.2000006"))
    with pytest.raises(ValidationError):
        _part(Decimal("-0.1"))
    with pytest.raises(ValidationError):
        _part(Decimal("NaN"))


def test_source_tables():
    assert set(typing.get_args(m.SourceTable)) == EXPOSED_TABLES
    assert len(typing.get_args(m.SourceTable)) == 8


def test_catalogue_entry_and_errors():
    with pytest.raises(ValidationError):
        m.CatalogueEntry(id="Bad Id", kind="incentive", label="legal", status="active", title_fr="a", title_ar="b")
    with pytest.raises(ValidationError):
        m.Condition(field="project.unknown", op="eq", value=1)
    assert m.SubjectNotFound("zone_hidden").reason == "zone_hidden"
    with pytest.raises(ValueError):
        m.SubjectNotFound("other")
    assert issubclass(m.ConfigError, ValueError)
    assert issubclass(m.DataNotImported, RuntimeError) and issubclass(m.DataChanged, RuntimeError)


def test_citation_text_id_and_quote_are_optional():
    old = m.Citation(text="t", article="Art. 1", version="v")
    assert (old.text_id, old.quote) == (None, None)
    full = m.Citation(text="t", article="Art. 1", version="v", text_id="fictif-test", quote="Un extrait.")
    assert (full.text_id, full.quote) == ("fictif-test", "Un extrait.")


def test_citation_problem_reason_is_closed():
    problem = m.CitationProblem(entry_id="e", reason="text_not_found")
    assert (problem.entry_id, problem.reason) == ("e", "text_not_found")
    with pytest.raises(ValidationError):
        m.CitationProblem(entry_id="e", reason="invented")


def test_models_build_a_result():
    version = m.DataVersion(run_id="r", content_digest="d", finished_at=NOW)
    config = m.ConfigRef(file="tools.yaml", digest="x", status="to_confirm")
    lot = m.LotFacts(lot_id=1, area_column="area_subdivided", footprint_status="ok", centroid=GeoPoint(lon=1.0, lat=2.0))
    result = m.LotSearchResult(lots=[lot], total=1, total_source=m.CountSource(rows=[_ref()]), returned=1,
                               data_version=version, config=config)
    assert result.code_meanings == "undocumented"


def test_health_is_static():
    h = contract.health()
    assert (h.module, h.status, h.db_schema) == ("dalila_tools", "ok", None)
    assert contract.SCHEMA is None


def test_contract_reexports_every_model():
    for name in contract.__all__:
        assert hasattr(contract, name), name
    for model in _all_models():
        if not model.__name__.startswith("_") and model.__name__ != "CitationProblem":
            assert getattr(contract, model.__name__) is model
    # the citation verifier's diagnostic is internal: it is never part of a tool output
    assert "CitationProblem" not in contract.__all__


@pytest.mark.parametrize("field,zero,below", [
    ("investment_amount", Decimal("0"), Decimal("0").next_minus()),
    ("direct_jobs", 0, -1),
    ("area_needed", 0, -1),
])
def test_profile_zero_accepted_negative_refused(field, zero, below):
    assert getattr(m.ProjectProfileInput(**{field: zero}), field) == zero
    with pytest.raises(ValidationError, match=field):
        m.ProjectProfileInput(**{field: below})


def test_profile_decimal_boundary_values():
    assert m.ProjectProfileInput(investment_amount=Decimal("0.000001")).investment_amount == Decimal("0.000001")
    with pytest.raises(ValidationError):
        m.ProjectProfileInput(investment_amount=Decimal("-0.000001"))
    with pytest.raises(ValidationError):
        m.ProjectProfileInput(investment_amount=Decimal("NaN"))


def test_profile_amount_field_states_its_unit():
    assert "TND" in m.ProjectProfileInput.model_fields["investment_amount"].description


@pytest.mark.parametrize("name", ["check_incentives", "qualify_project"])
def test_catalogue_tool_descriptions_state_amount_unit(name):
    description = {tool.name: tool.description for tool in contract.TOOLS}[name]
    assert "investment_amount" in description and "Tunisian dinars (TND)" in description
