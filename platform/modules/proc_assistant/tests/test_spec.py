"""The briefing spec validates under the agent skeleton and keeps the plan's shape."""
import inspect
import unicodedata
from typing import get_args

import pytest

from modules.agent.contract import FORBIDDEN_TOOL_WORDS, TEXT_KEYS, AgentSpec, alphabet_problems
from modules.proc_assistant import briefing
from modules.proc_assistant.briefing import TOPIC_QUESTIONS, build_spec
from modules.proc_assistant.contract import BriefingTopic, ReplyLanguage
from modules.grounding.contract import grounding_problems

LANGUAGES = get_args(ReplyLanguage)
TOPICS = get_args(BriefingTopic)
TOOL_OF_ROUTE = {
    "at_risk": "lots_at_risk", "tender": "tender_status", "save_tender": "save_tender_options",
    "save_all": "save_all_options", "schedule": "commission_schedule", "what_if": "what_if_evaluation",
    "alerts": "current_alerts", "portfolio": "open_portfolio", "execution_status": "execution_status",
}


def _has_digit(text: str) -> bool:
    return any(unicodedata.numeric(ch, None) is not None for ch in text)


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("topic", [None, *TOPICS])
def test_spec_validates_under_the_skeleton(language, topic):
    spec = build_spec(language, topic, can_read_risk=True)
    assert isinstance(spec, AgentSpec)
    assert (spec.route_task, spec.bind_task, spec.draft_task) == (
        "proc.briefing_route", "proc.briefing_bind", "proc.briefing_draft")


def test_full_spec_routes_in_order():
    spec = build_spec("fr", can_read_risk=True)
    assert [r.name for r in spec.routes] == [*TOPICS, "reminder_help", "out_of_scope"]
    assert {r.name: r.tools for r in spec.routes if r.tools} == {t: [n] for t, n in TOOL_OF_ROUTE.items()}


def test_the_nine_topics_map_to_routes():
    assert set(TOPICS) == set(TOOL_OF_ROUTE)
    assert len(TOPICS) == 9
    assert {r.name for r in build_spec("fr", can_read_risk=True).routes} >= set(TOPICS)


@pytest.mark.parametrize("topic", TOPICS)
def test_topic_gives_exactly_its_route(topic):
    spec = build_spec("fr", topic, can_read_risk=True)
    assert [r.name for r in spec.routes] == [topic]
    assert [t.name for t in spec.tools] == [TOOL_OF_ROUTE[topic]]


def test_every_route_but_the_fixed_replies_has_exactly_one_tool():
    for route in build_spec("fr", can_read_risk=True).routes:
        if route.name in ("reminder_help", "out_of_scope", "risk_reserved"):
            assert route.tools == [] and set(route.reply) == {"fr", "ar", "en"}
        else:
            assert len(route.tools) == 1 and route.reply is None


def test_no_tool_name_holds_a_forbidden_word():
    for tool in build_spec("fr", can_read_risk=True).tools:
        assert not (set(tool.name.split("_")) & FORBIDDEN_TOOL_WORDS)


def test_every_tool_is_confidential_and_read_only():
    tools = build_spec("fr", can_read_risk=True).tools
    assert len(tools) == 9
    for tool in tools:
        assert tool.level == "confidential"
        assert tool.effect == "read"
        # the execution tool reads its figures from the context, filled by code (#159): the model binds none
        assert tool.context_params == (list(briefing.EXECUTION_CONTEXT) if tool.name == "execution_status"
                                       else ["language"])
        assert tool.opaque_fields == ["summary", "items.line"]
        assert tool.required_fields == ["summary", "items.line"]
        assert tool.units == {}


def test_each_tool_function_takes_exactly_its_input_fields():
    for tool in build_spec("fr", can_read_risk=True).tools:
        assert list(inspect.signature(tool.func).parameters) == list(tool.input_model.model_fields)


def test_no_model_visible_text_holds_a_digit():
    for language in LANGUAGES:
        for spec in [build_spec(language, can_read_risk=True), *(build_spec(language, t, can_read_risk=True) for t in TOPICS)]:
            assert not _has_digit(spec.system_prompt)
            for route in spec.routes:
                assert not _has_digit(route.description)
            for tool in spec.tools:
                assert not _has_digit(tool.description)
                for by_language in tool.labels.values():
                    assert not any(_has_digit(t) for t in by_language.values())
    for by_language in TOPIC_QUESTIONS.values():
        assert not any(_has_digit(t) for t in by_language.values())


def test_texts_cover_every_key_in_three_languages():
    spec = build_spec("fr", can_read_risk=True)
    assert set(spec.texts) == set(TEXT_KEYS)
    assert all({"fr", "ar", "en"} <= set(v) for v in spec.texts.values())


def test_topic_questions_cover_every_topic_in_three_languages():
    assert set(TOPIC_QUESTIONS) == set(TOPICS)
    assert all(set(v) == {"fr", "ar", "en"} for v in TOPIC_QUESTIONS.values())


def test_line_labels_cover_every_key_in_three_languages():
    assert set(briefing._LINE_LABELS) == {"summary", "items.line"}
    for key, by_language in briefing._LINE_LABELS.items():
        assert {"fr", "ar", "en"} <= set(by_language), key
        assert all(by_language[lang].strip() for lang in ("fr", "ar", "en")), key
        assert alphabet_problems(by_language["en"]) == [], key


def test_english_texts_are_grounded():
    spec = build_spec("en", can_read_risk=True)
    texts = [by_language["en"] for by_language in [*spec.texts.values(), briefing.REMINDER_HELP,
                                                    briefing.DRAFT_FAILED, briefing.OUT_OF_SCOPE,
                                                    briefing.RISK_RESERVED]]
    assert len(texts) == len(spec.texts) + 4
    for text in texts:
        assert grounding_problems(text, []) == [], text
        assert alphabet_problems(text) == [], text


def test_prompt_follows_the_language_and_tunisian_asks_for_arabic_script():
    fr, ar, aeb, en = (build_spec(language, can_read_risk=True).system_prompt for language in ("fr", "ar", "aeb", "en"))
    assert "jeton" in fr and "simulés" in fr
    assert en == briefing._PROMPT_EN and "token" in en and "simulated" in en
    assert '"an"' in en and '"several"' in en and '"many"' in en
    assert en not in (fr, ar, aeb)
    assert aeb.startswith(ar) and aeb != ar
    assert "التونسية" in aeb and "التونسية" not in ar


def test_unknown_language_or_topic_is_refused():
    with pytest.raises(ValueError):
        build_spec("de")
    with pytest.raises(ValueError):
        build_spec("fr", "award")
    assert build_spec("en", can_read_risk=True).system_prompt


def test_task_constants():
    assert (briefing.ROUTE_TASK, briefing.BIND_TASK, briefing.DRAFT_TASK) == (
        "proc.briefing_route", "proc.briefing_bind", "proc.briefing_draft")
