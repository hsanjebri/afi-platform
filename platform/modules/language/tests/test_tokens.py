import pytest

from modules.language.tests.timing import bounded
from modules.language.tokens import (
    chunks,
    fact_tokens,
    is_arabizi_word,
    letter_counts,
    normalize_digits,
    word_tokens,
)

LEXICONS = [frozenset(), frozenset({"3aslema", "sba7"})]


def facts(text, words=frozenset()):
    return [f"{t.kind}:{t.canonical}" for t in fact_tokens(text, words)]


def scan(text, words=frozenset()):
    return fact_tokens(text, words)


@pytest.mark.parametrize("words", LEXICONS)
@pytest.mark.parametrize(
    "ident", ["lot7", "Lot7", "ref3", "html5", "bonjour2", "TEST-A-07", "m2", "covid19", "B2", "10h30"]
)
def test_reviewer_identifiers_are_protected(ident, words):
    toks = fact_tokens(f"voir {ident} ici", words)
    assert [(t.kind, t.raw) for t in toks] == [("id", ident)]
    assert not is_arabizi_word(ident, words)
    assert ident.casefold() not in word_tokens(f"voir {ident} ici", words)


def test_lexicon_word_is_arabizi_not_fact():
    words = frozenset({"3aslema"})
    for w in ("3aslema", "3ASLEMA"):
        assert fact_tokens(w, words) == []
        assert is_arabizi_word(w, words)
        assert word_tokens(w, words) == ["3aslema"]


def test_sba7_depends_on_lexicon():
    assert is_arabizi_word("sba7", frozenset({"sba7"}))
    assert fact_tokens("sba7", frozenset({"sba7"})) == []
    assert not is_arabizi_word("sba7", frozenset())
    assert facts("sba7") == ["id:sba7"]


def test_url_and_email_are_single_tokens():
    text = "voir (https://example.test/a3b?x=7), ou test3@example.test. Merci www.Example.test/x9"
    toks = scan(text)
    assert [(t.kind, t.raw) for t in toks] == [
        ("url", "https://example.test/a3b?x=7"),
        ("email", "test3@example.test"),
        ("url", "www.Example.test/x9"),
    ]
    assert all(text[t.start:t.end] == t.raw for t in toks)


def test_handle_and_hashtag():
    kinds = {c.raw: c.kind for c in chunks("@user #tag a@b.test http://x.test mot")}
    assert kinds == {"@user": "handle", "#tag": "handle", "a@b.test": "email",
                     "http://x.test": "url", "mot": "word"}
    assert facts("@lot7 #5") == ["id:lot7", "num:5"]


def test_dates_times_ranges_are_cmp():
    for text in ("12/03/2026", "2026-03-12", "10:30", "10-20", "1.2.3"):
        assert facts(text) == [f"cmp:{text}"]


def test_accented_identifiers_whole():
    assert facts("réf3") == ["id:réf3"]
    assert facts("néf3") == ["id:néf3"]
    assert facts("réf3") != facts("néf3")
    assert facts("Zürich2") == ["id:Zürich2"]
    assert facts("İstanbul34") == ["id:İstanbul34"]
    for s in ("réf3", "néf3", "Zürich2", "İstanbul34"):
        assert scan(s)[0].raw == s


def test_arabic_letter_plus_digit_is_whole_id():
    assert facts("ب500") == ["id:ب500"]
    assert facts("حي5") == ["id:حي5"]
    assert facts("ب500") != facts("500")


def test_combining_mark_stays_in_run():
    decomposed = "réf3"
    toks = scan(decomposed)
    assert [(t.kind, t.raw) for t in toks] == [("id", decomposed)]


def test_trailing_sentence_dot_not_in_token():
    assert facts("Voir lot7.") == ["id:lot7"]
    assert facts("Total 12.") == ["num:12"]
    assert scan("lot7.")[0].end == 4


def test_empty_whitespace_emoji_give_no_tokens():
    for text in ("", "   \n\t", "😀🎉", "- _ / ."):
        assert fact_tokens(text, frozenset()) == []
        assert word_tokens(text, frozenset()) == []


def test_raw_preserves_original_bytes():
    toks = scan("montant ١٢ ici")
    assert toks[0].raw == "١٢"
    assert toks[0].canonical == "12"
    assert (toks[0].start, toks[0].end) == (8, 10)
    assert normalize_digits("١٢a٣۴") == "12a34"


def test_word_tokens_and_letter_counts():
    words = frozenset({"sba7"})
    assert word_tokens("Bonjour lot7 sba7 100 TND https://a.test مرحبا", words) == ["bonjour", "sba7", "مرحبا"]
    assert letter_counts("abc مرحبا 12 é") == (5, 4)


ADVERSARIAL = ["a-" * 100000, "1." * 100000, "1 " * 100000, "3a" * 100000, "http://" + "a" * 200000,
               "a@" * 100000, "١٬" * 100000, "-1" * 100000, "1 250 " * 33000, "€1 " * 66000]


@pytest.mark.parametrize("text", ADVERSARIAL)
def test_linear_on_adversarial_input(text):
    for variant in (text, text.replace(" ", "")):
        assert len(variant) >= 100000
        for function in (fact_tokens, word_tokens):
            with bounded(f"tokens.{function.__name__}.{text[:6]}"):
                function(variant, frozenset({"sba7"}))
