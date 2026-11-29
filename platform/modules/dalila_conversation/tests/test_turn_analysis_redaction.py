"""Only redacted text reaches a model, and only when the exact payload is stable under a second redaction."""
import pytest

from modules.dalila_conversation import contract, turn_analysis
from modules.dalila_conversation.tests.analysis_helpers import FakeDecide
from modules.guards import contract as guards

EMAIL = "ali.ben@example.tn"


@pytest.fixture
def fake(monkeypatch):
    fake = FakeDecide(0.9)
    monkeypatch.setattr(turn_analysis.inference, "decide", fake)
    return fake


def test_redaction_changes_payload_no_call(fake):
    assert guards.redact_personal_data(f"écrivez à {EMAIL}").text != f"écrivez à {EMAIL}"
    assert contract.analyse_turn(f"écrivez à {EMAIL}") is None
    assert fake.requests == []


def test_pii_removed_before_decide(fake):
    prepared = turn_analysis.prepare_text(f"écrivez à {EMAIL} ou au 98 123 456")
    assert prepared is not None and EMAIL not in prepared and "98 123 456" not in prepared
    assert contract.analyse_turn(prepared) is not None
    assert len(fake.requests) == 4
    for request in fake.requests:
        assert all(EMAIL not in m.content and "98 123 456" not in m.content for m in request.messages)
    assert "[EMAIL]" in fake.requests[0].messages[1].content


def test_visitor_text_goes_only_in_the_user_message(fake):
    contract.analyse_turn("je cherche un lot")
    for request in fake.requests:
        assert [(m.role, m.level) for m in request.messages] == [("system", "public"), ("user", "confidential")]
        assert request.messages[1].content == "je cherche un lot"
        assert "je cherche un lot" not in request.messages[0].content


def test_prepare_text_blank_after_nothing_is_none():
    assert turn_analysis.prepare_text("   ") is None
    assert turn_analysis.prepare_text("je cherche un lot") == "je cherche un lot"
