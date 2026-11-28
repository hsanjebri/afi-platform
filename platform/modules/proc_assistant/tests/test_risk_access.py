"""The briefing serves risk and decision-model outputs only to RISK_READERS (#162): the gate is code, placed before
the tool runs, in the spec and in the no-model fallback. Every tender here is invented."""
import re
import unicodedata
from typing import get_args

import pytest

from modules.agent import contract as agent
from modules.agent.contract import AgentReply
from modules.proc_assistant import briefing, service, tools
from modules.proc_assistant.briefing import RISK_RESERVED, build_spec
from modules.proc_assistant.contract import (
    RISK_READERS, RISK_TOPICS, BriefingRequest, BriefingTopic, ReplyLanguage, can_read_risk,
)
from modules.proc_assistant.tests.test_service import (  # noqa: F401  (clean_tracing is an autouse fixture)
    FACTS, OUTPUT, FakeModels, clean_tracing, stub, use_models,
)

READ_ROLES = ["procurement_officer", "committee_secretariat", "director_general",
              "evaluation_member", "technical", "finance"]
NON_READERS = [frozenset({"finance"}), frozenset({"technical"}), frozenset({"evaluation_member"}), frozenset()]
TOPICS = get_args(BriefingTopic)
OPEN_TOPICS = ["alerts", "portfolio", "execution_status"]
RISK_TOOLS = {"lots_at_risk", "tender_status", "save_tender_options", "save_all_options", "what_if_evaluation",
              "commission_schedule"}
ALL_TOOLS = RISK_TOOLS | {"current_alerts", "open_portfolio", "execution_status"}
RISK_PATTERNS = [r"risque \d+ ?%", r"risk \d+", "الخطر"]
LANGUAGES = get_args(ReplyLanguage)


def brief(request, roles):
    return service.brief(request, actor_id="u1", actor_roles=frozenset(roles))


@pytest.fixture
def risk_tools_spy(monkeypatch):
    """Every risk tool records its call, then fails: `brief` swallows errors, so the record is the proof."""
    calls = []
    for name in ("lots_at_risk", "tender_status", "save_tender_options", "save_all_options", "what_if_evaluation",
                 "commission_schedule"):
        def spy(*args, _name=name, **kwargs):
            calls.append(_name)
            raise AssertionError(f"{_name} must not run")
        monkeypatch.setattr(tools, name, spy)
    return calls


# ---- the role test ----------------------------------------------------------------------------------

@pytest.mark.parametrize("role, expected", [(r, r in RISK_READERS) for r in READ_ROLES])
def test_can_read_risk_each_read_role(role, expected):
    assert can_read_risk({role}) is expected
    assert expected is (role in {"procurement_officer", "committee_secretariat", "director_general"})


def test_can_read_risk_boundaries():
    assert can_read_risk(set()) is False
    assert can_read_risk([]) is False
    assert can_read_risk({"finance", "director_general"}) is True
    assert can_read_risk({"legal_admin"}) is False
    assert can_read_risk({"dalila_admin", "procurement_officer"}) is True
    assert can_read_risk(["committee_secretariat"]) is True
    assert can_read_risk(frozenset({"technical", "evaluation_member", "finance"})) is False


def test_risk_topics_are_briefing_topics():
    assert RISK_TOPICS <= set(TOPICS)
    assert set(TOPICS) - RISK_TOPICS == set(OPEN_TOPICS)
    assert len(RISK_TOPICS) == 6


# ---- the spec ---------------------------------------------------------------------------------------

def test_reader_spec_holds_every_tool():
    spec = build_spec("fr", can_read_risk=True)
    assert {t.name for t in spec.tools} == ALL_TOOLS
    assert "risk_reserved" not in {r.name for r in spec.routes}


def test_non_reader_spec_holds_no_risk_tool():
    spec = build_spec("fr", can_read_risk=False)
    assert {t.name for t in spec.tools} == {"current_alerts", "open_portfolio", "execution_status"}
    names = [r.name for r in spec.routes]
    assert not set(names) & set(RISK_TOPICS)
    assert names == [*OPEN_TOPICS, "risk_reserved", "reminder_help", "out_of_scope"]
    reserved = next(r for r in spec.routes if r.name == "risk_reserved")
    assert reserved.tools == [] and reserved.reply == RISK_RESERVED


def test_build_spec_defaults_to_no_risk():
    assert not {t.name for t in build_spec("fr").tools} & RISK_TOOLS
    assert not {t.name for t in build_spec("fr", "at_risk").tools}


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("topic", sorted(RISK_TOPICS))
def test_non_reader_risk_topic_spec_is_the_reserved_route(topic, language):
    spec = build_spec(language, topic, can_read_risk=False)
    assert [r.name for r in spec.routes] == ["risk_reserved"] and spec.tools == []


@pytest.mark.parametrize("topic", OPEN_TOPICS)
def test_non_reader_open_topic_spec_is_unchanged(topic):
    assert build_spec("fr", topic, can_read_risk=False).model_dump() == build_spec("fr", topic,
                                                                                   can_read_risk=True).model_dump()


# ---- brief ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("roles", NON_READERS, ids=["finance", "technical", "evaluation_member", "no_role"])
@pytest.mark.parametrize("topic", sorted(RISK_TOPICS))
def test_non_reader_direct_risk_topic_is_reserved_without_model(monkeypatch, risk_tools_spy, topic, roles):
    models = FakeModels()
    use_models(monkeypatch, models)
    reply = brief(BriefingRequest(topic=topic), roles)
    assert (reply.outcome, reply.route, reply.model_written) == ("out_of_scope", "risk_reserved", False)
    assert reply.text == RISK_RESERVED["fr"]
    assert models.decide_requests == [] and models.generate_requests == []
    assert risk_tools_spy == []
    assert not [s for s in reply.trace if s.node == "call_tools"]


@pytest.mark.parametrize("language, key", [("fr", "fr"), ("ar", "ar"), ("aeb", "ar"), ("en", "en")])
def test_reserved_reply_follows_the_language(monkeypatch, risk_tools_spy, language, key):
    use_models(monkeypatch, FakeModels())
    reply = brief(BriefingRequest(topic="at_risk", language=language), {"finance"})
    assert (reply.outcome, reply.language, reply.text) == ("out_of_scope", language, RISK_RESERVED[key])


def test_non_reader_risk_question_reaches_the_reserved_route(monkeypatch, risk_tools_spy):
    spec = build_spec("fr", can_read_risk=False)
    choice = next(r.description for r in spec.routes if r.name == "risk_reserved")
    models = FakeModels(decide=[type("D", (), {"choice": choice})()])
    use_models(monkeypatch, models)
    reply = brief(BriefingRequest(question="Quels marchés sont à risque ?"), {"finance"})
    assert (reply.outcome, reply.route, reply.text) == ("out_of_scope", "risk_reserved", RISK_RESERVED["fr"])
    options = models.decide_requests[0].options
    assert choice in options and len(options) == len(spec.routes)
    assert risk_tools_spy == []


def test_reader_direct_risk_topic_still_answers(monkeypatch):
    seen = stub(monkeypatch)
    reply = brief(BriefingRequest(topic="at_risk"), {"director_general"})
    assert (reply.outcome, reply.route) == ("answered", "at_risk")
    assert {t.name for t in seen[0][0].tools} == {"lots_at_risk"}
    assert "62 %" in reply.text


def test_mixed_roles_read_risk(monkeypatch):
    seen = stub(monkeypatch)
    brief(BriefingRequest(topic="save_all"), {"finance", "director_general"})
    assert [r.name for r in seen[0][0].routes] == ["save_all"]


def test_no_model_non_reader_gets_no_risk_line(monkeypatch, risk_tools_spy):
    stub(monkeypatch, outcome="unavailable", route=None, facts=[], text="indisponible")
    for request in (BriefingRequest(topic="portfolio"), BriefingRequest(question="Quels lots sont à risque ?")):
        reply = brief(request, {"evaluation_member"})
        assert (reply.outcome, reply.route, reply.model_written) == ("unavailable", None, False)
        assert reply.text == briefing.TEXTS["unavailable"]["fr"]
        assert not any(re.search(p, reply.text) for p in RISK_PATTERNS)
    assert risk_tools_spy == []


def test_no_model_reader_keeps_at_risk_fallback(monkeypatch):
    stub(monkeypatch, outcome="unavailable", route=None, facts=[], text="indisponible")
    monkeypatch.setattr(tools, "lots_at_risk", lambda language: OUTPUT)
    reply = brief(BriefingRequest(question="Quels lots sont à risque ?"), {"director_general"})
    assert (reply.outcome, reply.route) == ("code_answer", "at_risk")
    assert "62 %" in reply.text


@pytest.mark.parametrize("topic", OPEN_TOPICS)
def test_open_topics_serve_non_readers(monkeypatch, topic):
    seen = stub(monkeypatch, route=topic)
    replies = {role: brief(BriefingRequest(topic=topic), {role}) for role in ("finance", "director_general")}
    assert {r.outcome for r in replies.values()} == {"answered"}
    assert [r.name for r in seen[0][0].routes] == [topic]


# ---- the fixed text ---------------------------------------------------------------------------------

def test_reserved_text_has_no_figure():
    for language, text in RISK_RESERVED.items():
        assert not any(unicodedata.numeric(ch, None) is not None for ch in text), language


def test_reserved_text_every_language():
    assert set(RISK_RESERVED) == {"fr", "ar", "en"}
    assert all(text.strip() for text in RISK_RESERVED.values())
