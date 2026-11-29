"""The agent spec and the route decision: read-only tools (R8), digit-free prompts, no route call for a code-picked
route, and a model decision that maps back to a route, sees only redacted text and fails to `None`."""
import unicodedata
import pytest
from pydantic import BaseModel, ConfigDict

from modules.agent import contract as agent
from modules.dalila_assistant import prompts, routes, spec
from modules.dalila_assistant.routes.base import RouteResult
from modules.inference import contract as inference
from modules.inference.contract import CallUsage, Decision, GenerateResult

LANGS = ("fr", "ar", "en", "de", "tr")
ALL_ROUTES = tuple(routes.ROUTE_MODULES)
CODE_TEXT = {lang: "Réponse écrite par le code." for lang in LANGS}
PHONE = "+216 98 765 432"
CIN = "09876543"


def _usage() -> CallUsage:
    return CallUsage(provider="fake", model="fake", latency_ms=0, trace_id="t")


def _has_digit(text: str) -> bool:
    return any(unicodedata.numeric(ch, None) is not None for ch in text)


def _word_routes():
    return [routes.definition(name) for name in ALL_ROUTES if routes.definition(name).model_words]


def _result_for(definition) -> RouteResult:
    return RouteResult(output=definition.output_model.model_construct(), code_text=dict(CODE_TEXT), model_words=True)


class Facts(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str
    lots: int


class FakeRoute:
    name = "zone_facts"
    description_fr = "Informations enregistrées sur une zone industrielle."
    output_model = Facts
    opaque_fields = frozenset({"name"})
    model_words = True
    prompt_hint = {lang: "Présentez la zone." for lang in LANGS}

    def run(self, call, ctx):  # pragma: no cover - never called here
        raise AssertionError


class Models:
    """Fake inference: records every request; `decide` answers with `choice`, or raises `error`."""

    def __init__(self, choice: str | None = None, error: Exception | None = None, draft: str = "Voici la zone."):
        self.decides: list = []
        self.generates: list = []
        self.choice, self.error, self.draft = choice, error, draft

    def decide(self, request):
        self.decides.append(request)
        if self.error is not None:
            raise self.error
        choice = self.choice if self.choice is not None else request.options[0]
        return Decision(task=request.task, choice=choice,
                        probabilities={o: (1.0 if o == choice else 0.0) for o in request.options}, usage=_usage())

    def generate(self, request):
        self.generates.append(request)
        return GenerateResult(task=request.task, text=self.draft, usage=_usage())


@pytest.fixture
def models(monkeypatch):
    fake = Models()
    monkeypatch.setattr(inference, "decide", fake.decide)
    monkeypatch.setattr(inference, "generate", fake.generate)
    return fake


def test_the_word_routes_are_the_five_the_plan_names():
    assert {d.name for d in _word_routes()} == {"zone_facts", "lot_facts", "compare_lots", "next_lot", "equipment"}


@pytest.mark.parametrize("language", LANGS)
@pytest.mark.parametrize("script", ["latin", "arabic"])
def test_every_tool_is_read_only(language, script):
    for definition in _word_routes():
        result = _result_for(definition)
        built = spec.build_spec(definition, result, language, script)
        assert [route.name for route in built.routes] == [definition.name]
        assert len(built.tools) == 1
        tool = built.tools[0]
        assert tool.effect == "read"
        assert tool.input_model.model_fields == {} and tool.context_params == []
        assert tool.func() is result.output
        assert (built.route_task, built.bind_task, built.draft_task) == (
            "dalila.assistant_route", "dalila.assistant_route", "dalila.assistant_draft")
        assert built.max_redrafts == 1


@pytest.mark.parametrize("route", [r for r in ALL_ROUTES if r not in
                                   {"zone_facts", "lot_facts", "compare_lots", "next_lot", "equipment"}])
def test_a_code_only_route_never_gets_a_spec(route):
    definition = routes.definition(route)
    output = definition.output_model.model_construct() if definition.output_model else None
    with pytest.raises(ValueError):
        spec.build_spec(definition, RouteResult(output=output, code_text=dict(CODE_TEXT), model_words=True), "fr",
                        "latin")


def test_a_word_route_result_marked_code_only_never_gets_a_spec():
    with pytest.raises(ValueError):
        spec.build_spec(FakeRoute(), RouteResult(output=Facts(name="Z", lots=4), code_text=dict(CODE_TEXT)), "fr",
                        "latin")


def test_no_digit_in_any_prompt_or_description():
    texts = [*prompts.SYSTEM.values(), prompts.ARABIZI_SUFFIX, prompts.DERJA_SUFFIX, prompts.ROUTE_SYSTEM,
             prompts.OFF_TOPIC_OPTION]
    for name in ALL_ROUTES:
        definition = routes.definition(name)
        texts.append(definition.description_fr)
        texts.extend(definition.prompt_hint.values())
    assert set(prompts.SYSTEM) == set(LANGS)
    assert [t for t in texts if _has_digit(t)] == []
    for language in LANGS:
        for script in ("latin", "arabic"):
            assert not _has_digit(spec.system_prompt(language, script, "Indice.", derja=True))


def test_system_prompt_carries_the_arabizi_and_derja_suffixes():
    assert spec.system_prompt("ar", "latin").endswith(prompts.ARABIZI_SUFFIX)
    assert spec.system_prompt("ar", "arabic", derja=True).endswith(prompts.DERJA_SUFFIX)
    assert prompts.ARABIZI_SUFFIX not in spec.system_prompt("ar", "arabic")
    assert spec.system_prompt("fr", "latin", "Présentez la zone.").endswith(" Présentez la zone.")


def test_single_route_spec_makes_no_route_call(models):
    built = spec.build_spec(FakeRoute(), RouteResult(output=Facts(name="Zone nord", lots=4), code_text=dict(CODE_TEXT),
                                                     model_words=True), "fr", "latin")
    reply = agent.run(built, agent.AgentRequest(question="Parlez-moi de la zone nord.", language="fr",
                                                level="internal"))
    assert models.decides == []
    assert [r.task for r in models.generates] == ["dalila.assistant_draft"]
    assert reply.outcome == "answered" and reply.text == "Voici la zone."
    assert "4" in {f.display for f in reply.facts if f.source == "tool"}   # the model saw the route's own output


def test_choose_route_maps_the_model_choice_back_to_a_route(models):
    models.choice = routes.definition("equipment").description_fr
    assert spec.choose_route("une zone avec une gare ?", "fr") == "equipment"
    request = models.decides[0]
    assert request.task == "dalila.assistant_route"
    assert request.options_level == "public"
    expected = [routes.definition(name).description_fr for name in ALL_ROUTES if name != "guided_choice"]
    assert request.options == [*expected, "hors sujet"]


@pytest.mark.parametrize("route", [r for r in ALL_ROUTES if r != "guided_choice"])
def test_choose_route_maps_every_offered_route(models, route):
    models.choice = routes.definition(route).description_fr
    assert spec.choose_route("question", "ar") == route


def test_choose_route_gives_off_topic_on_the_off_topic_option(models):
    models.choice = "hors sujet"
    assert spec.choose_route("quel temps fait-il ?", "fr") == "off_topic"
    assert len(models.decides) == 1


@pytest.mark.parametrize("error", [inference.NoModelAvailable("down"), RuntimeError("boom"), TimeoutError()])
def test_choose_route_gives_none_on_an_exception(models, error):
    models.error = error
    assert spec.choose_route("une question", "fr") is None


def test_choose_route_gives_none_when_a_route_module_fails(models, monkeypatch):
    def broken(name):
        raise ImportError(name)
    monkeypatch.setattr(routes, "definition", broken)
    assert spec.choose_route("une question", "fr") is None
    assert models.decides == []


def test_choose_route_sends_the_redacted_text(models):
    spec.choose_route(f"Appelez-moi au {PHONE}, CIN {CIN}, pour un terrain.", "fr")
    request = models.decides[0]
    sent = " ".join(m.content for m in request.messages) + " ".join(request.options)
    assert PHONE not in sent and "98 765 432" not in sent and CIN not in sent
    assert "terrain" in request.messages[-1].content
