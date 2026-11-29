"""Route `incentives`: the "no written source" path, rendered evaluations with article and version, and failures."""
import re

import pytest

from modules.dalila_assistant.models import ItemBlock
from modules.dalila_assistant.routes import definition
from modules.dalila_assistant.routes import incentives as route
from modules.dalila_assistant.routes.base import AssistantState, RouteCall, RouteContext
from modules.dalila_tools import contract as tools

LANGS = ("fr", "ar", "en", "de", "tr")
REF = tools.ConfigRef(file="config/catalogue.yaml", digest="0" * 64, status="to_confirm")


def ctx(language="fr", focus_zone=None):
    return RouteContext(state=AssistantState(focus_zone_code=focus_zone), language=language,
                        script="arabic" if language == "ar" else "latin", device_id="d" * 32)


def call(zone_code=None):
    return RouteCall(route="incentives", zone_code=zone_code, query="quels avantages pour mon projet ?")


def evaluation(entry_id, outcome, presented_as="cited_rule", article="Art. 7", version="v2", label="legal"):
    cite = tools.Citation(text="Décret fictif", text_id="fictif-decret", article=article, version=version,
                          quote="le zorbilon est exonéré")
    return tools.EntryEvaluation(
        entry=tools.CatalogueRef(entry_id=entry_id, label=label, status="active", citation=cite),
        title_fr=f"Avantage {entry_id}", title_ar=f"امتياز {entry_id}", outcome=outcome, presented_as=presented_as)


def result(kind, evaluations=(), empty=False):
    return tools.CatalogueResult(kind=kind, evaluations=list(evaluations),
                                 empty_reason="no_written_source" if empty else None, catalogue=REF)


def test_definition_is_code_only():
    spec = definition("incentives")
    assert spec.name == "incentives" and spec.model_words is False
    assert not re.search(r"\d", spec.description_fr)
    assert set(spec.prompt_hint) == set(LANGS)


@pytest.mark.parametrize("language", LANGS)
def test_empty_catalogue_gives_no_written_source(language):
    """The shipped catalogue is empty (no zone in focus, so no data read): no rule, no figure is stated."""
    out = definition("incentives").run(call(), ctx(language))
    assert out.outcome == "no_written_source"
    assert out.model_words is False
    assert out.code_text == route.NO_SOURCE_TEXT
    assert out.code_text["fr"] == ("Aucune source écrite ne permet encore d'indiquer des avantages ; "
                                   "un conseiller de l'AFI vous répondra.")
    assert set(out.code_text) == set(LANGS)
    for text in out.code_text.values():
        assert not re.search(r"\d", text)
        assert "Art" not in text and "article" not in text.lower()
    assert out.blocks == [] and out.citations == []


def test_both_tools_are_asked_for_the_focus_zone(monkeypatch):
    seen = []

    def fake(kind):
        def tool(**profile):
            seen.append((kind, profile))
            return result(kind, empty=True)
        return tool

    monkeypatch.setattr(tools, "check_incentives", fake("incentive"))
    monkeypatch.setattr(tools, "qualify_project", fake("qualification"))
    out = definition("incentives").run(call(), ctx(focus_zone=41))
    assert out.outcome == "no_written_source"
    assert seen == [("incentive", {"zone_code": 41}), ("qualification", {"zone_code": 41})]
    assert out.focus.zone_code == 41
    seen.clear()
    definition("incentives").run(call(zone_code=12), ctx(focus_zone=41))
    assert seen == [("incentive", {"zone_code": 12}), ("qualification", {"zone_code": 12})]


@pytest.mark.parametrize("language", LANGS)
def test_evaluations_render_items_with_article_and_version(monkeypatch, language):
    applies = evaluation("a", "applies", article="Art. 7", version="v2", label="legal")
    unknown = evaluation("b", "undetermined", presented_as="to_confirm", article="Art. 9", version="v3",
                         label="contractual")
    monkeypatch.setattr(tools, "check_incentives", lambda **_: result("incentive", [applies, unknown]))
    monkeypatch.setattr(tools, "qualify_project", lambda **_: result("qualification", empty=True))
    out = definition("incentives").run(call(), ctx(language))
    assert out.outcome == "code_answer" and out.model_words is False
    items = [b for b in out.blocks if isinstance(b, ItemBlock)]
    assert len(items) == 2
    assert "Art. 7" in items[0].text and "v2" in items[0].text
    assert "Art. 9" in items[1].text and "v3" in items[1].text
    assert route.OUTCOME_TEXT["cited_rule"][language] in items[0].text
    assert route.OUTCOME_TEXT["undetermined"][language] in items[1].text
    assert route.OUTCOME_TEXT["cited_rule"][language] not in items[1].text
    assert [(c.kind, c.article, c.version, c.label) for c in out.citations] == [
        ("catalogue", "Art. 7", "v2", "legal"), ("catalogue", "Art. 9", "v3", "contractual")]
    assert out.citations[0].excerpt == "le zorbilon est exonéré"
    for lang in LANGS:
        assert "Art. 7" in out.code_text[lang] and "Art. 9" in out.code_text[lang]
        assert route.OUTCOME_TEXT["undetermined"][lang] in out.code_text[lang]
    assert out.code_text["fr"].count("non déterminé sans votre profil") == 1
    assert [e.entry_id for e in out.output.entries] == ["a", "b"]


def test_does_not_apply_is_stated_as_undetermined(monkeypatch):
    """The visitor's profile is unknown here: only `applies` is stated as applying."""
    monkeypatch.setattr(tools, "check_incentives", lambda **_: result("incentive", [evaluation("c", "does_not_apply")]))
    monkeypatch.setattr(tools, "qualify_project", lambda **_: result("qualification", empty=True))
    out = definition("incentives").run(call(), ctx())
    assert "non déterminé sans votre profil" in out.code_text["fr"]
    assert "s'applique" not in out.code_text["fr"]


@pytest.mark.parametrize("failing", ["check_incentives", "qualify_project"])
@pytest.mark.parametrize("error", [RuntimeError("boom"), tools.DataNotImported(), tools.SubjectNotFound("zone_hidden")])
def test_tool_exception_gives_unavailable(monkeypatch, failing, error):
    def boom(**_):
        raise error

    monkeypatch.setattr(tools, "check_incentives", lambda **_: result("incentive", empty=True))
    monkeypatch.setattr(tools, "qualify_project", lambda **_: result("qualification", empty=True))
    monkeypatch.setattr(tools, failing, boom)
    out = definition("incentives").run(call(), ctx(focus_zone=3))
    assert out.outcome == "unavailable"
    assert out.code_text == route.UNAVAILABLE_TEXT
    assert out.blocks == [] and out.citations == [] and out.model_words is False

