"""Until the incentive catalogue has entries, the answer is « no written source », never a stated rule (#132, #297)."""
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask
from modules.dalila_conversation.tests.conversation_helpers import using
from modules.dalila_conversation.tests.free_text_helpers import free_world
from modules.dalila_tools import contract as tools


def test_the_shipped_catalogue_is_empty(monkeypatch):
    with using(free_world()):
        assert tools.check_incentives().evaluations == [] and tools.qualify_project().evaluations == []


def test_an_incentive_question_is_no_source_and_states_no_rule():
    reply, state = ask("quelles incitations pour mon projet ?", state=STEPS["zone"], language="fr")
    assert (reply.outcome, reply.route, reply.citations) == ("no_source", "incentives", [])
    assert "Aucune source écrite" in reply.text
    # a rule would carry a figure, a percentage, a duration or a verb of entitlement: none of that is in the text
    assert not any(ch.isdigit() for ch in reply.text) and "%" not in reply.text
    assert "droit" not in reply.text.lower() and "exonér" not in reply.text.lower()
    assert state.last_route == "incentives"


def test_in_every_language_the_refusal_is_the_fixed_text():
    from modules.dalila_conversation.free_texts import FREE_TEXTS

    for language in ("fr", "ar", "en", "de", "tr"):
        reply, _ = ask("incentives", state=STEPS["zone"], language=language)
        assert reply.text == FREE_TEXTS["no_incentive_source"][language]


def _catalogue(monkeypatch, citation):
    from modules.dalila_conversation import answers

    entry = tools.EntryEvaluation(
        entry=tools.CatalogueRef(entry_id="inc-1", label="legal", status="to_confirm", citation=citation),
        title_fr="Prime X", title_ar="منحة", outcome="undetermined", presented_as="to_confirm")
    result = tools.CatalogueResult(kind="incentive", evaluations=[entry],
                                   catalogue=tools.ConfigRef(file="c", digest="d", status="to_confirm"))
    monkeypatch.setattr(answers.tools, "check_incentives", lambda **_: result)


def test_an_entry_with_no_citation_is_never_presented_as_a_rule(monkeypatch):
    _catalogue(monkeypatch, None)
    reply, _ = ask("quelles incitations ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "no_source" and reply.citations == []


def test_a_cited_entry_is_answered_with_its_article_version_and_rule_type(monkeypatch):
    _catalogue(monkeypatch, tools.Citation(text="Code des incitations", article="art. 12", version="2026-01",
                                           quote="Une prime est prévue."))
    reply, _ = ask("quelles incitations ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "answered"
    assert [(c.document, c.version, c.rule_kind, c.quote) for c in reply.citations] == [
        ("Code des incitations art. 12", "2026-01", "legal", "Une prime est prévue.")]
