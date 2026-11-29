"""The language list shown by the admin console is the language type itself."""
from typing import get_args

from modules.dalila_conversation import contract


def test_list_languages_equals_the_lang_type_in_order():
    assert contract.list_languages() == list(get_args(contract.Lang))
    assert {"ar", "fr"} <= set(contract.list_languages())


def test_list_languages_returns_a_copy():
    found = contract.list_languages()
    found.append("xx")
    assert "xx" not in contract.list_languages()
