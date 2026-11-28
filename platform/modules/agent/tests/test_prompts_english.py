import hashlib
import re

import pytest

from modules.agent import prompts
from modules.agent.contract import TEXT_KEYS, TOKEN_PATTERN, alphabet_problems
from modules.agent.placeholders import is_invisible_char, is_numeric_char

from .fakes import FakeModels
from .test_graph import BAD, GOOD, agent, gen, go

TOKEN_RE = re.compile(TOKEN_PATTERN)
FRENCH_RULES_SHA = "6f5fc233ac27e108c4c24dd11041285bbffbd1efc1fa0e5c15c69fd3920ff292"
FRENCH_FEEDBACK_SHA = "e1de4cba7c2e24fc97c4680efd9e0cbfa5d027da2b42689360ee900342a5db0a"
PROMPT = "Tu réponds aux questions sur les délais."


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def system_message(models: FakeModels) -> str:
    return models.generate_requests[0].messages[0].content


def test_french_and_arabic_draft_message_unchanged(monkeypatch):
    assert sha(prompts.DRAFT_RULES) == FRENCH_RULES_SHA
    assert sha(prompts.feedback([("a", None)])) == FRENCH_FEEDBACK_SHA
    assert sha(prompts.feedback([("a", None)], "ar")) == FRENCH_FEEDBACK_SHA
    for language in ("fr", "ar", "de"):
        expected = f"{PROMPT}\nLangue de la réponse : {language}.\n{prompts.DRAFT_RULES}"
        assert prompts.draft_system(PROMPT, language) == expected
        models = FakeModels(generate=[gen(GOOD)])
        go(monkeypatch, agent(), models, language=language)
        assert system_message(models) == expected


def test_english_draft_message_has_no_french_rule(monkeypatch):
    expected = f"{PROMPT}\nReply language: English.\n{prompts.DRAFT_RULES_EN}"
    assert prompts.draft_system(PROMPT, "en") == expected
    models = FakeModels(generate=[gen(GOOD)])
    go(monkeypatch, agent(), models, language="en")
    message = system_message(models)
    assert message == expected
    assert prompts.DRAFT_RULES not in message
    assert "Langue de la réponse" not in message
    assert "Règles de rédaction" not in message
    assert not any(is_numeric_char(c) for c in TOKEN_RE.sub("", prompts.DRAFT_RULES_EN))
    assert "⟦" in prompts.DRAFT_RULES_EN and "•" in prompts.DRAFT_RULES_EN


def test_default_texts_have_english():
    assert set(prompts.DEFAULT_TEXTS) == set(TEXT_KEYS)
    for key in TEXT_KEYS:
        text = prompts.DEFAULT_TEXTS[key]["en"]
        assert text and prompts.fixed_text({}, key, "en") == text
        assert alphabet_problems(text) == [], (key, text)
        assert not any(is_numeric_char(c) or is_invisible_char(c) for c in TOKEN_RE.sub("", text)), text
        assert text != prompts.DEFAULT_TEXTS[key]["fr"]


def test_feedback_english(monkeypatch):
    problems = [("missing_required", "⟦F2⟧"), ("blank", None)]
    text = prompts.feedback(problems, "en")
    assert text.startswith(prompts.FEEDBACK_HEAD_EN) and text.endswith(prompts.FEEDBACK_TAIL_EN)
    assert "missing_required ⟦F2⟧, blank" in text
    assert prompts.FEEDBACK_HEAD not in text and prompts.FEEDBACK_TAIL not in text
    assert prompts.feedback(problems) == prompts.feedback(problems, "fr")
    for part in (prompts.FEEDBACK_HEAD_EN, prompts.FEEDBACK_TAIL_EN, text):
        assert not any(is_numeric_char(c) or is_invisible_char(c) for c in TOKEN_RE.sub("", part))
    models = FakeModels(generate=[gen(BAD), gen(GOOD)])
    go(monkeypatch, agent(), models, language="en")
    retry = models.generate_requests[1].messages[-1].content
    assert retry.startswith(prompts.FEEDBACK_HEAD_EN) and retry.endswith(prompts.FEEDBACK_TAIL_EN)
    models = FakeModels(generate=[gen(BAD), gen(GOOD)])
    go(monkeypatch, agent(), models, language="fr")
    assert models.generate_requests[1].messages[-1].content.startswith(prompts.FEEDBACK_HEAD)


@pytest.mark.parametrize("key", TEXT_KEYS)
def test_every_key_has_fr_ar_en(key):
    assert {"fr", "ar", "en"} <= set(prompts.DEFAULT_TEXTS[key])
