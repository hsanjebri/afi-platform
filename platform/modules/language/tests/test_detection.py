import pytest

from modules.language import detection, lexicon
from modules.language.contract import ALLOWED_SCRIPTS
from modules.language.detection import detect
from modules.language.normalize import normalize_arabic
from modules.language.tests.timing import bounded

FR_LONG = "nous avons besoin du délai pour cette offre merci"

SENTENCES = {
    "fr": ("Bonjour madame, nous avons besoin du délai pour cette offre.", "Latn"),
    "en": ("Thank you, please send the offer for this tender and we will review it.", "Latn"),
    "de": ("Guten Tag, ich habe die Frage und danke für die Antwort bitte.", "Latn"),
    "tr": ("Merhaba, teşekkür ederim, çok güzel bir gün için lütfen.", "Latn"),
    "aeb": ("3aslema, chnowa 3andi barcha mta3 offre w behi", "Latn"),
    "ar": ("مرحبا لقد وصلنا الان الذي يجب علينا هذا الاسبوع", "Arab"),
    "aeb-arab": ("برشا شنوا موش باهي", "Arab"),
    "arq": ("واش بزاف ماشي بصح راني هنا", "Arab"),
    "ayl": ("شلونك هلبه توا نبي شن", "Arab"),
}


@pytest.mark.parametrize("key", sorted(SENTENCES))
def test_one_clear_sentence_per_variety(key):
    text, script = SENTENCES[key]
    result = detect(text, use_model=False)
    assert result.language == key.split("-")[0]
    assert result.script == script
    assert result.confidence >= 0.6 and not result.low_confidence
    assert result.decided_by == "code" and result.model_status == "not_needed"


@pytest.mark.parametrize("text", ["", "   \n\t", "😀😀 🎉", "12345 6789", "https://example.org/a/b", "me@example.org",
                                  "https://example.org 2026-11-27 1500 TND"])
def test_empty_whitespace_emoji_digits_url_only_give_none(text):
    result = detect(text)
    assert result.language is None and result.script is None
    assert result.confidence == 0.0 and result.low_confidence
    assert result.decided_by == "none" and result.model_status == "not_needed"


def test_script_decided_by_code():
    assert detect("le délai du marché est fixé pour cette offre ما", use_model=False).script == "Latn"
    assert detect("لقد وصلنا الان الذي يجب hello", use_model=False).script == "Arab"
    # a tie of letter counts goes to Arab
    assert detect("ab جب", use_model=False).script == "Arab"


def test_two_distinct_tunisian_cues_beat_french():
    result = detect("3aslema chnowa nous avons besoin du délai pour cette offre merci", use_model=False)
    assert (result.language, result.script) == ("aeb", "Latn")
    assert result.mixed


def test_single_tunisian_greeting_in_long_french_is_french_low_confidence():
    result = detect("3aslema " + FR_LONG, use_model=False)
    assert result.language == "fr" and result.low_confidence and result.mixed
    assert result.confidence <= detection.MIXED_CAP


def test_single_cue_n7eb_in_french_not_confident():
    result = detect("n7eb " + FR_LONG, use_model=False)
    assert result.language == "fr" and result.low_confidence


def test_repeated_single_cue_counts_once():
    result = detect("n7eb n7eb n7eb nous avons besoin du délai pour cette offre merci", use_model=False)
    assert result.language == "fr" and result.low_confidence and result.mixed


def test_single_cue_with_majority_share_fires():
    # A single cue word type reaches a combined score of 2 at most, below the firing minimum of 3: it no longer
    # switches French off, so the answer is the dialect with low confidence (it used to be confident).
    result = detect("n7eb n7eb n7eb n7eb nous avons", use_model=False)
    assert result.language == "aeb" and result.script == "Latn"
    assert result.low_confidence and result.mixed
    fires = detect("n7eb n7eb 3andi 3andi nous avons", use_model=False)
    assert fires.language == "aeb" and not fires.low_confidence and fires.mixed
    alone = detect("n7eb n7eb n7eb", use_model=False)
    assert alone.language == "aeb"


def test_dialect_over_msa_needs_two_cues():
    one = detect("لقد يجب الذي هذا الاسبوع برشا في المكتب", use_model=False)
    assert one.language == "ar" and one.low_confidence and one.mixed
    two = detect("لقد يجب الذي برشا شنوا في المكتب", use_model=False)
    assert two.language == "aeb" and two.script == "Arab"


def test_identifier_is_not_a_tunisian_cue():
    result = detect("lot7 ref3 " + FR_LONG, use_model=False)
    assert result.language == "fr" and not result.low_confidence and not result.mixed


@pytest.mark.parametrize("text", ["bonjour", "bonjour madame", "hello thank", "danke bitte", "merhaba lütfen",
                                  "3aslema ya5i", "لقد الذي", "برشا شنوا", "واش بزاف", "نبي توا", "hello"])
def test_short_text_never_confident(text):
    result = detect(text, use_model=False)
    assert result.confidence <= detection.SHORT_CAP and result.low_confidence


def test_tie_gives_zero_confidence():
    result = detect("merci hello", use_model=False)  # fr 2 against en 2
    assert result.confidence == 0.0 and result.low_confidence and result.mixed


def test_no_cue_gives_script_default_with_zero_confidence():
    latn = detect("mkdj qsdf wxcv rtyu", use_model=False)
    assert (latn.language, latn.script, latn.confidence) == ("fr", "Latn", 0.0)
    arab = detect("غغغ ضضض ظظظ ططط", use_model=False)
    assert (arab.language, arab.script, arab.confidence) == ("ar", "Arab", 0.0)


def test_numbers_and_ids_do_not_count_as_cues():
    protected_only = detect("TEST-A-07 3 7 9 5 12 3.5 lot7 ref3 id9", use_model=False)
    assert protected_only.language is None and protected_only.script is None
    result = detect("TEST-A-07 3 7 9 5 12 3.5 lot7 ref3 mkdj qsdf wxcv", use_model=False)
    assert result.confidence == 0.0 and not result.mixed


def test_turkish_and_german_letters():
    tr = detect("çalışma ağır şey ığ", use_model=False)
    assert tr.language == "tr"
    de = detect("Mädchen Käse Äpfel", use_model=False)
    assert de.language == "de"
    sz = detect("grüßen Sie geehrte Frau", use_model=False)  # eszett cased entries still match
    assert sz.language == "de" and not sz.low_confidence
    istanbul = detect("İstanbul İzmir İyi", use_model=False)
    assert istanbul.language == "tr"
    fr = detect("été à l'école où", use_model=False)
    assert fr.language == "fr"


def test_lexicon_arabic_entries_are_normalised():
    offenders = [w for words in lexicon.ARAB.values() for w in words if normalize_arabic(w) != w]
    assert offenders == []
    for table in detection._ARAB.values():
        assert all(normalize_arabic(w) == w for w in table)


def test_arabic_text_is_normalised_before_matching():
    plain = detect("برشا شنوا", use_model=False)
    decorated = detect("بَرْشَا شْنُوّا", use_model=False)
    assert (plain.language, decorated.language) == ("aeb", "aeb")


def test_result_script_always_allowed():
    for text, _ in SENTENCES.values():
        r = detect(text, use_model=False)
        assert r.script in ALLOWED_SCRIPTS[r.language]


def test_long_input_is_bounded():
    worst = ("n7eb bonjour " + "x" * 50 + " ") * 4000
    big = "3aslema merci " * 80000
    assert len(worst) >= 200_000 and len(big) >= 1_000_000
    for text in (worst[:200_000], big[:1_000_000]):
        with bounded(f"detect.{len(text)}"):
            detect(text, use_model=False)


def test_character_cues_read_before_folding():
    # the only special letter is the eszett, which casefolds to "ss"
    de = detect("Die Straße ist lang und breit", use_model=False)
    assert de.language == "de"
    assert detection._char_cues("Straße") == {"de": 2}
    tr = detect("İstanbul ışık", use_model=False)
    assert tr.language == "tr"
    assert detection._char_cues("İyi") == {"tr": 2}
    # an identifier with an accented letter is protected and gives no cue
    assert detect("Zürich2 İzmir34", use_model=False).language is None


def test_cue_with_attached_particles_is_recognised():
    # "وبرشا" is و + برشا (Tunisian), "ونبو" is و + نبو (Libyan): the particle does not hide the cue
    assert detect("وبرشا", use_model=False).language == "aeb"
    assert detect("ونبو", use_model=False).language == "ayl"
    assert detect("وفبرشا", use_model=False).language == "aeb"  # two particles


def test_standard_arabic_word_starting_with_waw_is_not_a_false_cue():
    for word in ("وزير", "ولاية", "النبي"):  # strips to no cue; "النبي" would hit "نبي" if "ال" were stripped
        result = detect(f"{word} {word} {word}", use_model=False)
        assert result.language == "ar" and result.confidence == 0.0 and not result.mixed, word


def test_particle_strip_is_bounded():
    # three particles, and a strip leaving fewer than two letters, are not cues
    assert detect("وفوبرشا", use_model=False).confidence == 0.0
    assert detect("وبرشا"[:2], use_model=False).mixed is False


def test_tie_between_dialects_reports_standard_arabic():
    for text in ("برشا هكي", "هكي برشا"):  # one Tunisian and one Libyan weight-2 cue
        result = detect(text, use_model=False)
        assert (result.language, result.script) == ("ar", "Arab")
        assert result.confidence == 0.0 and result.low_confidence and result.mixed
