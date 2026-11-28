"""The reminder draft label follows the reply language; the stored draft keeps its own label."""
from datetime import date, datetime

import pytest

from kernel.config import get_settings
from modules.agent import contract as agent
from modules.proc_assistant import code_answer, service
from modules.proc_assistant.contract import BriefingRequest
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import contract as drafts

NOW = datetime(2026, 11, 28, 9, 0)
ALERT_ID = 7000


def stored_alert(alert_id):
    return contracts.StoredAlert(
        id=alert_id, alert_key="901.1:j120", lot_id="901.1", n=901, milestone="j120", level="overdue",
        due=date(2026, 11, 20), days_left=-8, rule_id="offer_validity_j120", kind="contractual",
        rule_status="active", source="Tracking sheet: opening + 1 + 120 days", message="invented",
        audience=["procurement_officer"], status="new", first_raised_at=NOW, last_seen_at=NOW)


@pytest.fixture(autouse=True)
def memory_store(monkeypatch):
    monkeypatch.setenv("DRAFTS_STORE", "memory")
    get_settings.cache_clear()
    drafts.reset_memory_store_for_tests()
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [stored_alert(ALERT_ID)])

    def forbidden(*a, **k):
        raise AssertionError("a reminder request never runs the graph")
    monkeypatch.setattr(agent, "run", forbidden)
    yield
    drafts.reset_memory_store_for_tests()
    get_settings.cache_clear()


def remind(**kw):
    return service.brief(BriefingRequest(reminder_alert_id=ALERT_ID, **kw), actor_id="u7",
                         actor_roles=frozenset({"procurement_officer"}))


def test_english_reply_draft_label():
    reply = remind(language="en")
    assert reply.language == "en" and reply.outcome == "draft_prepared"
    assert reply.draft.label == "draft to validate"
    assert reply.text == code_answer.TEXTS["draft_prepared"]["en"]
    assert "nothing is sent" in reply.text


def test_the_stored_draft_keeps_its_french_label():
    reply = remind(language="en")
    assert drafts.get_draft(reply.draft.id).draft.label == "projet à valider"


def test_arabic_reply_has_the_arabic_label():
    reply = remind(language="ar")
    assert reply.draft.label == "مشروع للمصادقة"


def test_default_label_stays_french():
    assert remind().draft.label == "projet à valider"
    assert remind(language="fr").draft.label == "projet à valider"
