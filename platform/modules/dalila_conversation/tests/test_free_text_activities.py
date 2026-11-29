"""« est-ce que je peux installer une activité de textile dans la zone A ? » is answered from `dalila_activities` (#297)."""
import pytest

from modules.dalila_conversation import answers
from modules.dalila_conversation.tests.free_text_helpers import STEPS, activity_answer, ask

QUESTION = "est-ce que je peux installer une activité de textile dans la zone A ?"


def _tool(monkeypatch, result):
    calls = []

    def check(zone_code, activity):
        calls.append((zone_code, activity))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(answers.activities, "check_activity", check)
    return calls


def test_allowed_activity_is_answered_with_its_source_and_rule_type(monkeypatch):
    calls = _tool(monkeypatch, activity_answer("allowed"))
    reply, state = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert calls == [(5, "textile")]
    assert (reply.outcome, reply.route, reply.model_written) == ("answered", "activities", False)
    assert "autorisée" in reply.text and "zone 5" in reply.text and "contractuelle" in reply.text
    assert [(c.document, c.page, c.rule_kind, c.stale) for c in reply.citations] == [
        ("cahier_zone_a.pdf", 3, "contractual", False)]
    assert reply.citations[0].quote == "Les activités textiles sont admises."
    assert reply.citations[0].version == "sha256:" + "ab" * 6
    assert state.last_route == "activities"


@pytest.mark.parametrize("kind, word", [("forbidden", "interdite"), ("conditional", "sous conditions")])
def test_forbidden_and_conditional_keep_the_ruling_wording(monkeypatch, kind, word):
    _tool(monkeypatch, activity_answer(kind, conditions=["Rejets traités sur place."]))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert word in reply.text and reply.outcome == "answered"
    assert "Rejets traités sur place." in reply.text


def test_a_stale_answer_is_labelled_stale_and_never_a_bare_authorisation(monkeypatch):
    _tool(monkeypatch, activity_answer("allowed", stale_because="le cahier des charges a changé"))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert "peut être périmée" in reply.text and "le cahier des charges a changé" in reply.text
    assert [c.stale for c in reply.citations] == [True]


def test_an_unconfirmed_table_answer_is_labelled_to_validate(monkeypatch):
    _tool(monkeypatch, activity_answer("allowed", confirmation_id=None))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert "À valider" in reply.text


def test_not_confirmed_zone_gives_no_firm_answer(monkeypatch):
    _tool(monkeypatch, activity_answer("not_confirmed", cite=False))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.outcome == "no_source" and "autorisée" not in reply.text and reply.citations == []


def test_unknown_activity_says_so_and_unknown_zone_is_no_source(monkeypatch):
    _tool(monkeypatch, activity_answer("unknown", cite=False))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert (reply.outcome, reply.citations) == ("no_source", [])
    from modules.dalila_activities.contract import ZoneNotFound

    _tool(monkeypatch, ZoneNotFound())
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.outcome == "no_source"


def test_ambiguous_activity_asks_which_one(monkeypatch):
    _tool(monkeypatch, activity_answer("unknown", candidates=["textile", "textile technique"], cite=False))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.outcome == "question" and "textile technique" in reply.text


def test_missing_zone_or_activity_is_asked_not_guessed(monkeypatch):
    calls = _tool(monkeypatch, activity_answer("allowed"))
    reply, _ = ask("est-ce qu'une activité de textile est autorisée ?", state=STEPS["governorate"], language="fr")
    assert reply.outcome == "question" and calls == []
    reply, _ = ask("quelles activités sont autorisées dans la zone A ?", state=STEPS["zone"], language="fr")
    assert reply.outcome == "question" and calls == []


def test_the_answer_is_written_in_the_visitors_language(monkeypatch):
    _tool(monkeypatch, activity_answer("allowed"))
    reply, _ = ask("is a textile activity allowed in Zone A?", state=STEPS["zone"], language="en")
    assert "is allowed" in reply.text and reply.language == "en"
    reply, _ = ask("هل يمكن نشاط textile في Zone A", state=STEPS["zone"], language="ar")
    assert "مسموح" in reply.text


def test_a_tool_failure_is_a_code_text_not_an_error(monkeypatch):
    _tool(monkeypatch, RuntimeError("down"))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.outcome == "fallback" and not reply.model_written
