import pytest

from modules.dalila_semantic import textprep
from modules.dalila_semantic.contract import MAX_LOOKUPS, MAX_TEXT_CHARS
from modules.dalila_semantic.tests.fakes import (
    FAKE_EMAIL, FAKE_PHONE, expanding_redact, failing_redact, real_redact,
)


def test_clean_removes_nul_controls_and_lone_surrogates():
    text = "a\x00b\x85c\ud800d\x01e\tf\ng"
    assert textprep.clean(text) == "abcde\tf\ng"


def test_words_keep_combining_marks():
    assert textprep.words("أَرْض") == ["أَرْض"]
    assert textprep.words("aéroport") == ["aéroport"]
    assert textprep.words("9at3a") == ["9at3a"]
    assert textprep.words("l'aéroport") == ["l", "aéroport"]
    assert textprep.words("port_mina") == ["port", "mina"]
    assert textprep.words("Terrain PLOT") == ["terrain", "plot"]


def test_ngram_order_and_cap():
    # 23 distinct words give 23 + 22 + 21 = 66 grams
    exact = [f"w{i}" for i in range(22)]
    grams, capped = textprep.ngrams(exact + ["last"], cap=66)
    assert len(grams) == 66 and not capped
    grams, capped = textprep.ngrams(exact + ["last"], cap=65)
    assert len(grams) == 65 and capped
    words = [f"w{i}" for i in range(30)]
    grams, capped = textprep.ngrams(words)
    assert len(grams) == MAX_LOOKUPS and capped
    assert grams[:4] == ["w0", "w0 w1", "w0 w1 w2", "w1"]
    assert max(len(g.split()) for g in grams) == 3
    grams, capped = textprep.ngrams(["a", "b", "a", "b"])
    assert grams == ["a", "a b", "a b a", "b", "b a", "b a b"]
    assert not capped


def test_ngram_exact_cap_has_no_flag():
    words = [f"w{i}" for i in range(22)] + ["z"]  # 22*3 - 3 + 3 = 66 grams in total
    all_grams, _ = textprep.ngrams(words, cap=1000)
    cap = len(all_grams)
    assert textprep.ngrams(words, cap=cap) == (all_grams, False)
    grams, capped = textprep.ngrams(words, cap=cap - 1)
    assert len(grams) == cap - 1 and capped


def test_for_model_redacts():
    text, cut = textprep.for_model(f"ecrire a {FAKE_EMAIL} ou {FAKE_PHONE} svp terrain", real_redact)
    assert FAKE_EMAIL not in text and FAKE_PHONE not in text and "terrain" in text
    assert not cut


def test_for_model_defaults_to_guards_redaction():
    text, _ = textprep.for_model(f"mail {FAKE_EMAIL}")
    assert FAKE_EMAIL not in text


def test_for_model_bound_after_expansion():
    text, cut = textprep.for_model("x" * MAX_TEXT_CHARS, expanding_redact)
    assert len(text) == MAX_TEXT_CHARS and cut
    text, cut = textprep.for_model("a" * (MAX_TEXT_CHARS - 1), expanding_redact)
    assert len(text) == MAX_TEXT_CHARS - 1 and not cut
    text, cut = textprep.for_model("a" * MAX_TEXT_CHARS, expanding_redact)
    assert len(text) == MAX_TEXT_CHARS and not cut


def test_for_model_cleans_after_redaction():
    text, _ = textprep.for_model("terrain", lambda t: t + "\x00\ud800 plot")
    assert text == "terrain plot"


def test_for_model_redaction_failure():
    with pytest.raises(textprep.PrepFailed) as info:
        textprep.for_model("terrain", failing_redact)
    assert info.value.reason == "redaction_failed"
    with pytest.raises(textprep.PrepFailed) as info:
        textprep.for_model("terrain", lambda t: None)
    assert info.value.reason == "redaction_failed"


@pytest.mark.parametrize("text", ["", "   ", "\x00", "\ud800", " \x00 \n"])
def test_for_model_blank(text):
    with pytest.raises(textprep.PrepFailed) as info:
        textprep.for_model(text, real_redact)
    assert info.value.reason == "blank"


def test_for_model_blank_after_redaction():
    with pytest.raises(textprep.PrepFailed) as info:
        textprep.for_model("terrain", lambda t: " ")
    assert info.value.reason == "blank"


def test_prepare_payload_redacts_the_joined_labels():
    pieces = ["25", "555", "777"]
    assert all(real_redact(piece) == piece for piece in pieces)  # harmless alone
    joined = " ".join(pieces)
    assert real_redact(joined) != joined
    payload = textprep.prepare_payload(f"terrain {joined}")
    for value in (joined, "25 555 777"):
        assert value not in payload
    assert "[PHONE]" in payload
    assert textprep.prepare_payload(joined, real_redact) == "[PHONE]"


def test_prepare_payload_failure_and_blank():
    with pytest.raises(textprep.PrepFailed) as info:
        textprep.prepare_payload("terrain", failing_redact)
    assert info.value.reason == "redaction_failed"
    with pytest.raises(textprep.PrepFailed) as info:
        textprep.prepare_payload("\x00", real_redact)
    assert info.value.reason == "blank"


def test_prepare_payload_cleans_around_redaction():
    assert textprep.prepare_payload("a\x00b", lambda t: t + "\ud800c") == "abc"
