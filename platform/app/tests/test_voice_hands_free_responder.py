"""#91 U4: the hands-free responder asks the real briefing agent, with the question only, and never prepares a draft.
`brief` and the known values are fakes: no model, no database."""
import pytest

from app import voice_hands_free as composition
from modules.proc_assistant import contract as assistant
from modules.voice import contract as voice

FACTS = ["AO 11, lot 2", "3", "2026-03-04"]


def reply(text, outcome="answered", **kw) -> assistant.BriefingReply:
    return assistant.BriefingReply(text=text, outcome=outcome, language="fr", route=None, model_written=False, **kw)


class FakeBrief:
    def __init__(self, result):
        self.result, self.calls = result, []

    def __call__(self, request, *, actor_id, actor_roles):
        self.calls.append((request, actor_id, tuple(actor_roles)))
        return self.result


def ask(text="quels lots sont à risque ?", language="fr", *, actor_id="dg-1", brief=None, known=lambda: FACTS):
    actor = composition.AdmittedActor()
    if actor_id:
        actor.admit(actor_id)
    responder = composition.briefing_responder(actor, brief=brief, known_values=known)
    return responder(voice.ResponderInput(text=text, language=language, session_id="s1", level="confidential"))


def test_the_briefing_agent_is_asked_the_question_only_as_the_director_general():
    brief = FakeBrief(reply("Le lot AO 11, lot 2 expire dans 3 jours."))
    ask(brief=brief)
    ((request, actor_id, roles),) = brief.calls
    assert request.model_dump(exclude_none=True) == {"question": "quels lots sont à risque ?"}
    assert request.reminder_alert_id is None and request.topic is None  # a spoken turn can never prepare a draft
    assert (actor_id, roles) == ("dg-1", ("director_general",))


def test_the_placeholder_responder_is_never_the_hands_free_answer(monkeypatch):
    monkeypatch.setattr(voice, "placeholder_responder", lambda request: pytest.fail("placeholder used"))
    monkeypatch.setattr(composition.assistant, "brief", FakeBrief(reply("Aucun lot critique.")))
    binding = composition.hands_free_factory()
    binding.on_admitted("dg-1")
    out = binding.responder(voice.ResponderInput(text="bonjour", session_id="s1", level="confidential"))
    assert out.text == "Aucun lot critique."


def test_a_checked_answer_is_spoken_at_internal():
    out = ask(brief=FakeBrief(reply("Le lot AO 11, lot 2 expire dans 3 jours, le 2026-03-04.")))
    assert (out.text, out.level) == ("Le lot AO 11, lot 2 expire dans 3 jours, le 2026-03-04.", "internal")


@pytest.mark.parametrize("text", ["Le lot expire dans 4 jours.", "Appelez Ali au +216 98 123 456."])
def test_an_unchecked_answer_is_shown_not_spoken(text):
    assert ask(brief=FakeBrief(reply(text))).level is None


@pytest.mark.parametrize("outcome", ["refused", "unavailable", "needs_input", "out_of_scope", "tool_failed",
                                     "draft_prepared"])
def test_only_an_answer_is_ever_spoken(outcome):
    assert ask(brief=FakeBrief(reply("Aucun lot critique.", outcome=outcome))).level is None


def test_nothing_known_means_nothing_spoken():
    assert ask(brief=FakeBrief(reply("Aucun lot critique.")), known=lambda: []).level is None


def test_known_values_failure_means_nothing_spoken(monkeypatch):
    def boom():
        raise RuntimeError("risk model down")

    monkeypatch.setattr(composition.assistant, "gather_briefing_facts", boom)
    assert composition.briefing_known_values() == []


def test_without_an_admitted_director_general_nothing_is_asked():
    brief = FakeBrief(reply("x"))
    with pytest.raises(PermissionError):
        ask(actor_id=None, brief=brief)
    assert brief.calls == []


def test_each_room_has_its_own_actor():
    a, b = composition.hands_free_factory(), composition.hands_free_factory()
    a.on_admitted("dg-a")
    assert b.responder.__closure__ is not a.responder.__closure__
    with pytest.raises(PermissionError):
        b.responder(voice.ResponderInput(text="x", session_id="s", level="confidential"))
