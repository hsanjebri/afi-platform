import time

import pytest

from modules.language import arabizi, lexicon, tokens


def conv(text, **kw):
    return arabizi.to_arabic(text, **kw)


def facts(text):
    return [t.raw for t in tokens.fact_tokens(text, lexicon.ARABIZI_WORDS)]


@pytest.mark.parametrize("word,expected", [
    ("mta3", "متاع"), ("n7eb", "نحب"), ("chnowa", "شنوا"), ("3andi", "عاندي"),
    ("ya5i", "ياخي"), ("9adech", "قادش"), ("3aslema", "عاسلما"), ("sba7", "سباح"),
])
def test_transliteration_table_consequences(word, expected):
    assert arabizi.transliterate_word(word) == expected


def test_digraphs_before_single_letters():
    assert arabizi.transliterate_word("kh") == "خ"
    assert arabizi.transliterate_word("gh") == "غ"
    assert arabizi.transliterate_word("dh") == "ذ"
    assert arabizi.transliterate_word("th") == "ث"
    assert arabizi.transliterate_word("sh") == "ش"
    assert arabizi.transliterate_word("ch") == "ش"
    assert arabizi.transliterate_word("ouk") == "أوك"  # word-initial ou
    assert arabizi.transliterate_word("kou") == "كو"


def test_identical_letters_collapse():
    assert arabizi.transliterate_word("tt") == "ت"
    assert arabizi.transliterate_word("mma") == "ما"


def test_reviewer_identifiers_untouched():
    for ident in ["lot7", "Lot7", "ref3", "html5", "bonjour2", "TEST-A-07", "m2", "covid19"]:
        text = f"3aslema {ident} n7eb"
        out = conv(text).text
        assert out == f"عاسلما {ident} نحب"


def test_lexicon_arabizi_converted():
    assert conv("3aslema").text == "عاسلما"
    assert conv("3ASLEMA!").text == "عاسلما!"


def test_sba7_converted_only_if_in_lexicon(monkeypatch):
    assert conv("sba7").text == "سباح"
    monkeypatch.setattr(lexicon, "ARABIZI_WORDS", frozenset(lexicon.ARABIZI_WORDS - {"sba7"}))
    assert conv("sba7").text == "sba7"
    monkeypatch.setattr(lexicon, "ARABIZI_WORDS", frozenset(lexicon.ARABIZI_WORDS | {"sba7"}))
    assert conv("sba7").text == "سباح"


def test_unknown_arabizi_word_left_latin():
    out = conv("n7eb ka3ba")
    assert out.text == "نحب ka3ba"
    assert out.kept_words == 0 and out.protected_tokens == 1


def test_numbers_dates_units_untouched():
    protected = ["12/03/2026", "10:30", "1 250 000 TND", "1,5", "250 TND", "100 m2", "-10", "١٢٫٥٠", "12,5 %"]
    for p in protected:
        text = f"3aslema {p} n7eb"
        assert conv(text).text == f"عاسلما {p} نحب", p


def test_url_email_handle_untouched():
    for p in ["https://example.org/a3b?x=7", "www.example.org", "ali7@example.org", "@ali3", "#sba7"]:
        text = f"3aslema {p} n7eb"
        assert conv(text).text == f"عاسلما {p} نحب", p


def test_french_word_in_mixed_sentence_kept_latin():
    text = "n7eb prix bonjour rendez-vous l'offre"
    assert conv(text).text == "نحب prix bonjour rendez-vous l'offre"


def test_word_also_french_not_converted():
    assert "la" not in lexicon.CONVERT_LEXICON and "ma" not in lexicon.CONVERT_LEXICON
    assert conv("la ma").text == "la ma"


def test_french_only_sentence_unchanged():
    text = "Bonjour, je voudrais le prix de l'offre n° 12 (lot7)."
    out = conv(text)
    assert out.text == text and out.converted_words == 0


def test_emoji_and_punctuation_preserved():
    assert conv("😀 3aslema!! ... n7eb ?\t\n").text == "😀 عاسلما!! ... نحب ?\t\n"


def test_empty_and_whitespace():
    for t in ["", "   ", "\n\t"]:
        out = conv(t)
        assert out.text == t and out.converted_words == out.kept_words == out.protected_tokens == 0
        assert out.refined is False and out.model_status == "not_needed"


def test_fact_tokens_raw_identical_before_and_after():
    text = ("3aslema 1 250 000 TND, -10 et 12,5 % le 12/03/2026 TEST-A-07 lot7 ref3 html5 covid19 m2 "
            "bonjour2 https://example.org/x ali@example.org n7eb")
    out = conv(text).text
    assert facts(out) == facts(text)


def test_counts():
    out = conv("3aslema bonjour n7eb lot7 12 TND @ali")
    assert out.converted_words == 2 and out.kept_words == 1 and out.protected_tokens == 3
    assert out.refined is False


def test_linear_on_long_input():
    unit = "3aslema bonjour lot7 1 250 TND a-b x@y.org zz9 "
    text = unit * (200_000 // len(unit))
    start = time.thread_time()
    out = conv(text)
    assert time.thread_time() - start < 2.0
    assert out.converted_words == text.count("3aslema")
    worst = "a" * 100_000 + "-1" * 50_000
    start = time.thread_time()
    conv(worst)
    assert time.thread_time() - start < 2.0


def test_refine_false_makes_no_model_call(monkeypatch):
    from modules.inference import contract as inference

    def boom(request):
        raise AssertionError("model called")

    monkeypatch.setattr(inference, "generate", boom)
    out = conv("3aslema", refine=False)
    assert out.model_status == "not_needed" and out.refined is False
