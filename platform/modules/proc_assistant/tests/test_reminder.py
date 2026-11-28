"""The reminder request: a pending draft made by code, only for an editor role, never validated or sent."""
import ast
import itertools
from datetime import date, datetime
from pathlib import Path

import pytest

from kernel.config import get_settings
from modules.agent import contract as agent
from modules.agent.contract import FORBIDDEN_TOOL_WORDS
from modules.proc_assistant import briefing, service
from modules.proc_assistant.contract import (
    BriefingRequest, ReminderAlertNotFound, ReminderNotAllowed, ReminderRejected,
)
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import contract as drafts

NOW = datetime(2026, 11, 28, 9, 0)


class ALERT:  # the alert id of the running test, fresh for each
    id = 0


def stored_alert(alert_id, status="new"):
    return contracts.StoredAlert(
        id=alert_id, alert_key="901.1:j120", lot_id="901.1", n=901, milestone="j120", level="overdue",
        due=date(2026, 11, 20), days_left=-8, rule_id="offer_validity_j120", kind="contractual",
        rule_status="active", source="Tracking sheet: opening + 1 + 120 days", message="invented",
        audience=["procurement_officer"], status=status, first_raised_at=NOW, last_seen_at=NOW)


ALERT_IDS = itertools.count(7000)


@pytest.fixture(autouse=True)
def fresh_alert():
    ALERT.id = next(ALERT_IDS)


@pytest.fixture(autouse=True)
def memory_store(monkeypatch, fresh_alert):
    """The trust gate on its memory store; each test owns a fresh alert id, so no draft of another test shows."""
    monkeypatch.setenv("DRAFTS_STORE", "memory")
    get_settings.cache_clear()
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [stored_alert(ALERT.id)])
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def no_graph(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a reminder request never runs the graph")
    monkeypatch.setattr(agent, "run", forbidden)


def drafts_of_alert():
    return drafts.list_drafts(target=f"alert:{ALERT.id}")


def remind(roles, alert_id=None, actor="u7", **kw):
    return service.brief(BriefingRequest(reminder_alert_id=alert_id or ALERT.id, **kw), actor_id=actor,
                         actor_roles=frozenset(roles))


def test_reminder_is_a_pending_draft():
    reply = remind({"procurement_officer"})
    assert reply.outcome == "draft_prepared" and reply.model_written is False and reply.route is None
    assert "projet à valider" in reply.text and "rien n'est envoyé" in reply.text
    ref = reply.draft
    assert ref.kind == "reminder_letter" and ref.status == "pending" and ref.label == "projet à valider"
    [stored] = drafts_of_alert()
    assert stored.id == ref.id and stored.status == "pending" and stored.decided_by is None
    assert stored.created_by == "u7" and stored.target == f"alert:{ALERT.id}"
    assert [e.action for e in drafts.get_draft(ref.id).history] == ["created"]


def test_reminder_text_follows_the_language():
    assert "مشروع" in remind({"director_general"}, language="ar").text
    assert remind({"director_general"}, language="ar").language == "ar"


def test_the_same_alert_twice_returns_the_same_draft():
    first = remind({"procurement_officer"})
    second = remind({"director_general"}, actor="u8")
    assert first.draft.id == second.draft.id and len(drafts_of_alert()) == 1


@pytest.mark.parametrize("roles", [{"finance", "procurement_officer"}, {"evaluation_member", "committee_secretariat"},
                                   {"director_general"}])
def test_multi_role_account_with_one_editor_role_is_allowed(roles):
    assert remind(roles).outcome == "draft_prepared"


@pytest.mark.parametrize("roles", [{"finance"}, {"evaluation_member", "technical"}, set()])
def test_reading_roles_only_are_refused(roles):
    with pytest.raises(ReminderNotAllowed):
        remind(roles)
    assert drafts_of_alert() == []


def test_unknown_alert_is_not_found():
    with pytest.raises(ReminderAlertNotFound):
        remind({"procurement_officer"}, alert_id=ALERT.id + 1)
    assert drafts_of_alert() == []


def test_resolved_alert_is_rejected(monkeypatch):
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [stored_alert(ALERT.id, status="resolved")])
    with pytest.raises(ReminderRejected):
        remind({"procurement_officer"})
    assert drafts_of_alert() == []


def test_the_reminder_never_decides_or_sends(monkeypatch):
    called = []
    for name in ("validate_draft", "discard_draft", "edit_draft", "render_document", "create_draft"):
        monkeypatch.setattr(drafts, name, lambda *a, _n=name, **k: called.append(_n))
    remind({"director_general"})
    assert called == []


def test_a_question_calls_no_acting_function(monkeypatch):
    """Spies record every call, any arguments, and never raise (`brief` would swallow a raise)."""
    called = []
    for name in ("reminder_from_alert", "create_draft", "validate_draft", "discard_draft", "edit_draft"):
        monkeypatch.setattr(drafts, name, lambda *a, _n=name, **k: called.append(_n))
    monkeypatch.setattr(agent, "run", lambda spec, request: agent.AgentReply(
        text="x", outcome="out_of_scope", route="reminder_help", facts=[], trace=[]))
    before = drafts.list_drafts()
    for question in ("relance pour l'alerte", "envoie un rappel"):
        service.brief(BriefingRequest(question=question), actor_id="u7", actor_roles=frozenset({"director_general"}))
        assert called == []
    assert drafts.list_drafts() == before


# every acting function of the drafts, contracts and execution contracts: create, edit, validate, discard,
# acknowledge, record, sync, replace, send, sign, notify, pay
FORBIDDEN_NAMES = frozenset({
    "create_draft", "edit_draft", "validate_draft", "discard_draft", "render_document",
    "acknowledge_alert", "sync_alerts", "repair_audit_trail", "record_event", "replace_all",
    "set_tender_location", "decide_plan_link", "record_delivery", "penalty_letter"})
ONLY_IN_SERVICE = frozenset({"reminder_from_alert"})  # the one explicit request, made by code in service.py


def identifiers(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            yield node.attr
        elif isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name
        elif isinstance(node, ast.alias):
            yield node.name.split(".")[-1]
            if node.asname:
                yield node.asname
        elif isinstance(node, ast.arg):
            yield node.arg
        elif isinstance(node, ast.keyword) and node.arg:
            yield node.arg


def test_module_never_calls_a_deciding_function():
    root = Path(__file__).resolve().parents[1]
    files = [p for p in root.rglob("*.py") if "tests" not in p.relative_to(root).parts]
    assert any(p.name == "service.py" for p in files)
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name in identifiers(tree):
            assert name not in FORBIDDEN_NAMES, f"{path.name}: {name}"
            assert name not in ONLY_IN_SERVICE or path.name == "service.py", f"{path.name}: {name}"
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Name) and call.func.id in ("getattr", "hasattr"):
                literal = len(call.args) > 1 and isinstance(call.args[1], ast.Constant) and isinstance(
                    call.args[1].value, str)
                assert literal, f"{path.name}:{call.lineno}: {call.func.id} with a computed attribute name"

    # the tool surface (tool names and the functions of tools.py) holds no decision verb as a whole word
    names = [t.name for t in briefing.build_spec("fr").tools]
    names += [n.name for n in ast.walk(ast.parse((root / "tools.py").read_text(encoding="utf-8")))
              if isinstance(n, ast.FunctionDef)]
    for name in names:
        assert not (set(name.lower().split("_")) & FORBIDDEN_TOOL_WORDS), name
