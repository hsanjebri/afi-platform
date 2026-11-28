"""English grounding: number words, quantity phrases with `a`/`an`/`another`, and the derived count words."""

import pytest

from modules.grounding import lexicon
from modules.grounding import reply as grounding
from modules.grounding.numerals import word_problems


def english_quantity_phrases() -> list[str]:
    phrases = ["Expiry is a day away.", "It expires in an hour.", "The deadline is a minute away.",
               "The extension lasts a semester.", "another week", "half a day", "The result is one.",
               "a long week", "an important day", "a good day", "a late tender", "a risky lot", "a quiet day"]
    for w in sorted(lexicon.EN_COUNT_WORDS):
        article = "an" if w[0] in "aeiou" else "a"
        phrases += [
            f"{article} {w}", f"another {w}", f"a whole {w}", f"a single {w}", f"a couple of {w}",
            f"a few {w}", f"several {w}", f"a dozen {w}", f"one {w}",
        ]
    return phrases


@pytest.mark.parametrize("phrase", english_quantity_phrases())
def test_generated_quantity_phrases_are_rejected(phrase):
    assert word_problems(phrase), phrase
    assert grounding.grounding_problems(phrase, []), phrase


def test_every_english_unit_word_is_covered():
    words = (
        "minute minutes hour hours day days week weeks month months semester semesters quarter year years "
        "fortnight tender tenders lot lots session alert step delay contract committee deadline "
        "offer bid dinar dinars"
    ).split()
    for w in words:
        assert w in lexicon.EN_COUNT_WORDS, w
    assert lexicon.EN_COUNT_WORDS <= lexicon.COUNTED_NOUNS | lexicon.UNIT_WORDS  # derived, not a separate list
    assert lexicon.EN_COUNT_WORDS == lexicon.COUNTED_NOUNS_EN | lexicon.UNIT_WORDS_EN


@pytest.mark.parametrize(
    "sentence",
    [
        "The tenders below need attention.",
        "This is a summary of the list.",
        "Please check the offer validity with the legal adviser.",
        "A decision belongs to the Director General.",
        "The committee meets as planned.",
        "As a reminder, the file is complete.",
        "Here is the situation of the tenders.",
    ],
)
def test_ordinary_sentences_pass(sentence):
    assert word_problems(sentence) == []
    assert grounding.grounding_problems(sentence, []) == []


def test_english_and_french_article_verdicts_match():
    assert "count_article" in word_problems("a tender is at risk")
    assert "count_article" in word_problems("un marché est à risque")
    assert word_problems("The tenders below need attention.") == []
    assert word_problems("Les marchés ci-dessous demandent attention.") == []


def test_french_verb_a_before_english_looking_words_passes():
    assert word_problems("Il y a plusieurs lots") == ["vague_quantity"]
    assert word_problems("il a du retard") == []


def test_the_two_word_window_reads_only_english_only_count_words():
    only = lexicon.EN_ONLY_COUNT_WORDS
    assert {"week", "day", "tender", "file"} <= only
    assert not only & {"lot", "lots", "point", "session", "minute", "dinar", "dinars"}  # also French count words
    assert not only & (lexicon.COUNTED_NOUNS - lexicon.COUNTED_NOUNS_EN | lexicon.UNIT_WORDS - lexicon.UNIT_WORDS_EN)
    assert "count_article" in word_problems("a long week")
    assert "count_article" in word_problems("a risky lot")  # a shared word, behind a word that is no French quantity
    assert word_problems("Il a deux belles minutes") == ["number_word"]  # French verdict unchanged
    assert word_problems("As a reminder, the file is complete.") == []
    assert "reminder" not in lexicon.EN_COUNT_WORDS and "point" in lexicon.EN_COUNT_WORDS


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("one", "number_word"), ("zero", "number_word"), ("fourth", "number_word"), ("fifth", "number_word"),
        ("sixth", "number_word"), ("seventh", "number_word"), ("eighth", "number_word"), ("ninth", "number_word"),
        ("tenth", "number_word"), ("fourths", "number_word"), ("fifths", "number_word"),
        ("quarter", "number_word"), ("quarters", "number_word"), ("thrice", "number_word"),
        ("some", "vague_quantity"), ("both", "vague_quantity"), ("numerous", "vague_quantity"),
        ("multiple", "vague_quantity"), ("various", "vague_quantity"),
        ("a few", "vague_quantity"), ("a lot", "vague_quantity"), ("a number", "vague_quantity"),
        ("a couple", "vague_quantity"), ("the majority", "vague_quantity"), ("the bulk", "vague_quantity"),
        ("contract", "count_article"), ("committees", "count_article"), ("deadline", "count_article"),
        ("offer", "count_article"), ("item", "count_article"),
        ("procedures", "count_article"), ("bids", "count_article"),
        ("another", "count_article"), ("additional", "count_article"), ("remaining", "count_article"),
        ("sole", "count_article"), ("couple", "count_article"), ("pair", "count_article"),
        ("working", "count_article"), ("business", "count_article"), ("calendar", "count_article"),
        ("fortnights", "count_article"), ("semester", "count_article"),
        ("observed", "measured_claim"), ("actual", "measured_claim"), ("actually", "measured_claim"),
        ("real", "measured_claim"), ("verified", "measured_claim"), ("proven", "measured_claim"),
        ("simulated", "measured_claim"),
    ],
)
def test_each_new_word_is_rejected(text, kind):
    if kind == "count_article":
        # a count word is rejected after `a`; a count-adjacent word beside the counting article `one`
        sentence = f"one {text}" if text in lexicon.COUNT_ADJACENT else f"a {text}"
        assert kind in word_problems(sentence), sentence
    else:
        assert kind in word_problems(text), text


def test_confirmed_counts_only_within_six_words_of_risk():
    assert "measured_claim" in word_problems("The risk is confirmed")
    assert "measured_claim" in word_problems("confirmed in the report about the risk")
    assert "measured_claim" not in word_problems("The meeting is confirmed")
    assert "measured_claim" not in word_problems("confirmed in the very long report about it and the risk")
