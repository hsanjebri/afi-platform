import pytest
from pydantic import ValidationError

from kernel.health import ModuleHealth
from modules.proc_assistant import contract, service
from modules.proc_assistant.contract import BriefingReply, BriefingRequest, health


def test_question_only_is_valid():
    assert BriefingRequest(question="Quels marchés sont à risque ?").topic is None


def test_topic_only_is_valid():
    assert BriefingRequest(topic="at_risk").question is None


def test_question_and_topic_are_valid():
    assert BriefingRequest(question="AO 901", topic="tender").topic == "tender"


def test_reminder_only_is_valid():
    assert BriefingRequest(reminder_alert_id=3).reminder_alert_id == 3


def test_reminder_with_question_is_refused():
    with pytest.raises(ValidationError):
        BriefingRequest(reminder_alert_id=3, question="relance")


def test_reminder_with_topic_is_refused():
    with pytest.raises(ValidationError):
        BriefingRequest(reminder_alert_id=3, topic="alerts")


def test_empty_request_is_refused():
    with pytest.raises(ValidationError):
        BriefingRequest()


def test_language_alone_is_refused():
    with pytest.raises(ValidationError):
        BriefingRequest(language="fr")


def test_reminder_id_zero_is_refused():
    with pytest.raises(ValidationError):
        BriefingRequest(reminder_alert_id=0)


def test_question_length_bounds():
    assert BriefingRequest(question="a" * 4000)
    with pytest.raises(ValidationError):
        BriefingRequest(question="a" * 4001)
    with pytest.raises(ValidationError):
        BriefingRequest(question="")


def test_unknown_language_is_refused():
    with pytest.raises(ValidationError):
        BriefingRequest(question="x", language="de")
    assert BriefingRequest(question="x", language="en").language == "en"
    assert BriefingRequest(question="x", language="aeb").language == "aeb"


def test_unknown_topic_and_extra_field_are_refused():
    with pytest.raises(ValidationError):
        BriefingRequest(topic="payments")
    with pytest.raises(ValidationError):
        BriefingRequest(question="x", other=1)


def test_reply_defaults():
    reply = BriefingReply(text="t", outcome="answered", language="fr", route=None, model_written=True)
    assert reply.grounding_problems == [] and reply.draft is None and reply.trace == []


def test_error_hierarchy():
    for error in (contract.ReminderNotAllowed, contract.ReminderAlertNotFound, contract.ReminderRejected):
        assert issubclass(error, contract.AssistantError)


def test_brief_delegates_with_frozen_roles(monkeypatch):
    seen = {}

    def fake(request, *, actor_id, actor_roles):
        seen.update(actor_id=actor_id, actor_roles=actor_roles)
        return "sentinel"

    monkeypatch.setattr(service, "brief", fake)
    assert contract.brief(BriefingRequest(topic="at_risk"), actor_id="u1", actor_roles=["a", "b"]) == "sentinel"
    assert seen == {"actor_id": "u1", "actor_roles": frozenset({"a", "b"})}


def test_health_is_ok():
    result = health()
    assert isinstance(result, ModuleHealth)
    assert result.status == "ok" and result.module == "proc_assistant" and result.db_schema is None
