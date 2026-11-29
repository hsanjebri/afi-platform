"""The agent's system prompt exists in every language and keeps the ban on numbers and units."""
import pytest

from modules.dalila_conversation.contract import LANGUAGES
from modules.dalila_conversation.spec import build_spec

MARKERS = {"fr": "Tu es Dalila", "ar": "أنت دليلة", "en": "You are Dalila", "de": "Du bist Dalila",
           "tr": "Sen Dalila"}


@pytest.mark.parametrize("language", LANGUAGES)
def test_each_language_has_its_own_prompt(language):
    spec = build_spec(language)
    assert MARKERS[language] in spec.system_prompt
    assert spec.name == "dalila_rank" and spec.texts


def test_the_five_prompts_differ():
    assert len({build_spec(language).system_prompt for language in LANGUAGES}) == 5


@pytest.mark.parametrize("language", ["en", "de", "tr"])
def test_the_prompt_forbids_numbers_units_and_decisions(language):
    prompt = build_spec(language).system_prompt.lower()
    forbidden = {"en": ("never write a number", "unit of measure", "do not reserve"),
                 "de": ("niemals eine zahl", "maßeinheit", "reserviere"),
                 "tr": ("asla bir sayı", "ölçü birimi", "rezerve etme")}[language]
    assert all(part in prompt for part in forbidden)


@pytest.mark.parametrize("unknown", ["ja", "", "FR", "es"])
def test_an_unknown_language_is_refused(unknown):
    with pytest.raises(ValueError):
        build_spec(unknown)
