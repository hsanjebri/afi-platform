"""The project study (#42) is offered for a chosen lot only; a lot that is only shown is not enough (#297)."""
from modules.dalila_conversation import answers
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask


def _compose(monkeypatch, error=None):
    seen = []

    def compose(request):
        seen.append((request.lot_id, request.lang))
        if error:
            raise error
        return object()

    monkeypatch.setattr(answers.study, "compose_study", compose)
    return seen


def test_a_chosen_lot_gets_the_study_tag(monkeypatch):
    seen = _compose(monkeypatch)
    reply, state = ask("je veux l'étude pdf", state=STEPS["done"], language="fr")
    assert seen == [(5002, "fr")]
    assert (reply.outcome, reply.route) == ("answered", "study")
    assert [(t.kind, t.ref) for t in reply.tags if t.kind == "PDF"] == [("PDF", 5002)]
    assert "rien n'est réservé ni envoyé" in reply.text
    assert state.focus_lot_id == 5002


def test_a_lot_only_shown_is_not_enough(monkeypatch):
    seen = _compose(monkeypatch)
    reply, _ = ask("je veux l'étude pdf du lot 5001", state=STEPS["done"], language="fr")
    assert reply.outcome == "question" and seen == [] and not [t for t in reply.tags if t.kind == "PDF"]
    reply, _ = ask("je veux l'étude pdf du lot 5001", state=STEPS["ranked"], language="fr")
    assert reply.outcome == "question" and seen == []


def test_study_languages_are_fr_ar_en(monkeypatch):
    seen = _compose(monkeypatch)
    for language, expected in (("ar", "ar"), ("en", "en"), ("de", "fr"), ("tr", "fr")):
        ask("study pdf", state=STEPS["done"], language=language)
        assert seen[-1][1] == expected


def test_a_missing_lot_and_an_outage(monkeypatch):
    _compose(monkeypatch, answers.study.StudyNotFound())
    reply, _ = ask("je veux l'étude pdf", state=STEPS["done"], language="fr")
    assert reply.outcome == "no_source"
    _compose(monkeypatch, RuntimeError("down"))
    reply, _ = ask("je veux l'étude pdf", state=STEPS["done"], language="fr")
    assert reply.outcome == "fallback"
