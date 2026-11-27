import re

from modules.language.lexicon import (
    ARAB,
    ARABIZI_WORDS,
    CONVERT_LEXICON,
    IDENTIFIER_PREFIXES,
    LATN,
    identifier_shaped,
)

REQUIRED = ("n7eb", "3aslema", "mta3", "3andi", "ya5i", "9adech", "sba7")
PLANTED = {"lot7", "ref3", "html5", "covid19", "no12", "bonjour2"}
UNIT_STEMS = {"m", "cm", "mm", "km", "dm", "kg", "ha", "h", "mp", "co", "l"}

FOREIGN = {w for lang in ("fr", "en", "de", "tr") for w in LATN[lang]} | {"bonjour"}


def _offenders(words) -> list[str]:
    return sorted(w for w in words if identifier_shaped(w, FOREIGN))


def _arabizi_check(words) -> None:
    assert _offenders(words) == []


def test_every_language_has_entries():
    for lang, words in LATN.items():
        assert len(words) >= 30, lang
    for lang, words in ARAB.items():
        assert len(words) >= 25, lang  # was 30: words that are ordinary standard Arabic were removed
    assert set(LATN) == {"fr", "en", "de", "tr", "aeb"}
    assert set(ARAB) == {"ar", "aeb", "arq", "ayl"}


def test_weights_are_1_or_2():
    for table in (LATN, ARAB):
        for lang, words in table.items():
            for word, weight in words.items():
                assert weight in (1, 2), (lang, word)


def test_latin_entries_lowercase_single_token():
    for lang, words in LATN.items():
        for word in words:
            assert word == word.lower(), (lang, word)
            assert word.strip() == word and word != "", (lang, word)
            assert re.fullmatch(r"[^\W_]+", word), (lang, word)


def test_latin_words_belong_to_one_language_only():
    seen: dict[str, str] = {}
    for lang, words in LATN.items():
        for word in words:
            assert word not in seen, (word, seen.get(word), lang)
            seen[word] = lang


def test_arabic_words_belong_to_one_variety_only():
    seen: dict[str, str] = {}
    for lang, words in ARAB.items():
        for word in words:
            assert word not in seen, (word, seen.get(word), lang)
            seen[word] = lang


def test_convert_lexicon_disjoint_from_other_latin_lexicons():
    others = {w for lang in ("fr", "en", "de", "tr") for w in LATN[lang]}
    assert CONVERT_LEXICON
    assert CONVERT_LEXICON.isdisjoint(others)
    assert CONVERT_LEXICON <= set(LATN["aeb"])
    assert all(w.isalpha() for w in CONVERT_LEXICON)
    # No Arabizi entry at all is a French, English, German or Turkish word.
    assert set(LATN["aeb"]).isdisjoint(others)


def test_arabizi_words_shape():
    assert ARABIZI_WORDS
    for word in ARABIZI_WORDS:
        assert word == word.lower(), word
        assert set(c for c in word if c.isdigit()) <= set("23579"), word
        assert not re.search(r"\d\d", word), word
        assert sum(c.isalpha() for c in word) >= 2, word


def test_arabizi_words_are_not_identifier_shaped():
    _arabizi_check(ARABIZI_WORDS)
    for word in ARABIZI_WORDS:
        stem = word.rstrip("0123456789")
        assert stem not in UNIT_STEMS or stem == word, word
        assert not re.fullmatch(r"[a-z]{1,2}\d", word), word
    for bad in ("lot7", "ref3", "html5", "bonjour2", "covid19", "m2", "co2", "mp3"):
        assert bad not in ARABIZI_WORDS
        assert bad not in LATN["aeb"]


def test_identifier_rule_catches_planted_entries():
    assert _offenders(PLANTED) == sorted(PLANTED)
    for planted in sorted(PLANTED):
        assert identifier_shaped(planted, FOREIGN), planted
    # The check can fail: a planted entry makes the assertion raise.
    for planted in sorted(PLANTED):
        try:
            _arabizi_check(ARABIZI_WORDS | {planted})
        except AssertionError:
            pass
        else:
            raise AssertionError(f"check did not fail on {planted}")


def test_required_entries_are_not_identifier_shaped():
    for word in REQUIRED:
        assert identifier_shaped(word, FOREIGN) is False, word


def test_required_entries_present():
    for word in REQUIRED:
        assert word in ARABIZI_WORDS, word
        assert word in LATN["aeb"], word
    for word in ("bonjour", "merci", "madame", "monsieur"):
        assert word in LATN["fr"], word


def test_identifier_shaped_edges():
    assert identifier_shaped("no12", set())
    assert identifier_shaped("the3", {"the"})
    assert not identifier_shaped("lot", FOREIGN)
    assert not identifier_shaped("123", FOREIGN)
    assert not identifier_shaped("n7", FOREIGN)
    assert not identifier_shaped("x9", set())


def test_no_single_letter_prefix():
    for prefix in IDENTIFIER_PREFIXES:
        assert sum(c.isalpha() for c in prefix) >= 2, prefix


def test_arabic_entries_have_no_tashkeel_or_hamza_seat():
    forbidden = set("أإآؤئةىـ") | {chr(c) for c in range(0x064B, 0x0660)} | {"ٰ"}
    for lang, words in ARAB.items():
        for word in words:
            assert not (set(word) & forbidden), (lang, word)
            assert word.strip() == word and " " not in word, (lang, word)
            assert all("ء" <= c <= "ي" for c in word), (lang, word)
