"""Which turns are analysed: typed text of at least 3 letters; never a button, never a bare number."""
import pytest

from modules.dalila_conversation import contract


def test_trigger_2_letters_false_3_true():
    assert contract.should_analyse("ok", is_button=False) is False
    assert contract.should_analyse("oui", is_button=False) is True
    assert contract.MIN_ANALYSIS_LETTERS == 3


def test_trigger_counts_letters_not_characters():
    assert contract.should_analyse("a1 2b", is_button=False) is False     # 2 letters among 5 characters
    assert contract.should_analyse("a1 2b c", is_button=False) is True    # 3 letters
    assert contract.should_analyse("نعم", is_button=False) is True        # Arabic letters count


@pytest.mark.parametrize("text", ["5000", "12 345", "٥٠٠٠", " 1 2 3 4 5 ", "+216 98 123 456"])
def test_trigger_digits_only_false(text):
    assert contract.should_analyse(text, is_button=False) is False


def test_trigger_button_false():
    assert contract.should_analyse("choice words here", is_button=True) is False
    assert contract.should_analyse("choice words here", is_button=False) is True
