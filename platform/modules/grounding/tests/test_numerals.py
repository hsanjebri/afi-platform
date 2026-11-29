import time

import pytest

from modules.grounding import lexicon
from modules.grounding.numerals import (
    arabic_candidates,
    arabizi_candidates,
    is_number_word,
    is_sign_word,
    is_unit_word,
    normalise_arabic,
    normalise_latin,
    word_problems,
)
from modules.grounding.tests import number_forms

AR_CARRIER = "الوضع الحالي للملف"
FR_CARRIER = "Le dossier est complet"

# ordinary words the plan lists as look-alikes of a number stem (must give no problem)
ALLOW_ARABIC = [
    "الثلاثاء", "ثلاثاء", "أثناء", "اثناء", "حماية", "الحماية", "مايو", "التسعيرة", "الأثمان", "الفصل",
    "الأولوية", "موحد", "الأحداث", "مربع", "مستند", "استلام", "قائمة", "دائما", "الأربعاء", "أربعاء",
    "توحيد", "احداث", "أحدث", "رماية", "الرماية", "تماية", "فصل", "مستندات",
]
ALLOW_SENTENCES = [
    "الحماية القانونية للملف",
    "يوم الثلاثاء وفي الأربعاء",
    "أثناء التقييم",
    "التسعيرة والأثمان",
    "قائمة المستندات دائما",
    "الأولوية للملف المستعجل",
    "نظام موحد للأحداث",
    "تاريخ مايو",
    "nos marchés suivis",
    "bloqué à l'étape",
    "une synthèse",
    "le dossier est complet",
    "mis à jour",
    "Il a besoin d'une validation",
    "la commission d'évaluation examine l'offre",
    "l'appel d'offres est ouvert",
    "tes dossiers et nos marchés",
    "le délai est prorogé",
    "ouverture des plis puis notification",
    "la garantie et la caution",
    "le fournisseur retenu est notifié",
    "chaque fois que le dossier change",
    "Voici une synthèse des marchés suivis",
    "فمة ملف جديد باش يتفتح",
    "الصفقة متاع المشروع",
    "اللجنة تراجع العرض",
    "المناقصة والإجراء والتمديد",
]


def _caught(words):
    return [w for w in words if "number_word" in word_problems(f"{AR_CARRIER} {w}")]


# ------------------------------------------------------------ carriers and normalisation


def test_carriers_alone_are_clean():
    assert word_problems(AR_CARRIER) == []
    assert word_problems(FR_CARRIER) == []


def test_normalise_arabic_rules():
    assert normalise_arabic("ثَلَاثَةٌ") == "ثلاثه"
    assert normalise_arabic("أإآٱ") == "اااا"
    assert normalise_arabic("مُؤَكَّد") == "موكد"
    assert normalise_arabic("مئة") == "ميه"
    assert normalise_arabic("مائة") == "مايه"
    assert normalise_arabic("المدرسى") == "المدرسي"
    assert normalise_arabic("كـــل") == "كل"
    assert normalise_arabic("ثلاثاء") == "ثلاثاء"  # standalone hamza kept
    assert normalise_arabic("ثلاثا") != normalise_arabic("ثلاثاء")


def test_normalise_latin_drops_accents():
    assert normalise_latin("Été") == "ete"
    assert normalise_latin("Façade") == "facade"


def test_candidates_of_the_reviewer_examples():
    stripped, stems = arabic_candidates("وبثلاثة")
    assert {"وبثلاثه", "بثلاثه", "ثلاثه"} <= stripped
    assert "ثلاث" in stems
    assert "واحد" in arabic_candidates("واحدا")[1]
    assert "ماي" in arabic_candidates("مائتان")[1]
    assert "ثلاثمايه" in arabic_candidates("ثلاثمائة")[0]
    assert "wahed" in arabizi_candidates("bwahed")[0]


def test_lexicon_entries_are_stored_normalised():
    for name in ("NUMBER_WORDS", "NUMBER_BIGRAMS", "VAGUE_QUANTIFIERS", "VAGUE_BIGRAMS", "COUNTED_QUANTIFIERS",
                 "COUNTED_NOUNS", "COUNT_ADJACENT", "UNIT_WORDS", "SIGN_WORDS", "MEASURED_WORDS"):
        for entry in getattr(lexicon, name):
            for part in entry.split(" "):
                arabic = any("؀" <= ch <= "ۿ" for ch in part)
                assert part == (normalise_arabic(part) if arabic else normalise_latin(part)), (name, entry)


# ------------------------------------------------------------ generated forms


def _assert_all_detected(label, forms, carrier):
    start = time.perf_counter()
    missed = [f for f in forms if "number_word" not in word_problems(f"{carrier} {f}")]
    print(f"\n[{label}] {len(forms)} forms generated, {len(missed)} missed, {time.perf_counter() - start:.1f}s")
    assert not missed, f"{len(missed)} undetected, first: {missed[:30]}"


def test_generated_arabic_numbers_rejected():
    forms = number_forms.arabic_number_forms()
    assert len(forms) > 50_000
    _assert_all_detected("arabic", forms, AR_CARRIER)


def test_generated_tunisian_numbers_rejected():
    forms = number_forms.tunisian_number_forms()
    _assert_all_detected("tunisian", forms, AR_CARRIER)


def test_generated_arabizi_numbers_rejected():
    forms = number_forms.arabizi_number_forms()
    _assert_all_detected("arabizi", forms, FR_CARRIER)


def test_generated_french_numbers_rejected():
    forms = []
    for n in number_forms.french_values():
        forms.extend(number_forms.french_number_words(n))
    assert len(number_forms.french_values()) == 1 + 1999 + 2000
    _assert_all_detected("french", forms, FR_CARRIER)


def test_french_generator_spot_checks():
    assert "quatre-vingts" in number_forms.french_number_words(80)
    assert "soixante-dix" in number_forms.french_number_words(70)
    assert "vingt et un" in number_forms.french_number_words(21)
    assert "deux cents" in number_forms.french_number_words(200)
    assert "deux cent trois" in number_forms.french_number_words(203)
    assert "mille" in number_forms.french_number_words(1000)
    assert "deux millions" in number_forms.french_number_words(2_000_000)


def test_generated_forms_never_collide_with_the_allow_list():
    forms = set(number_forms.arabic_number_forms()) | set(number_forms.tunisian_number_forms())
    forms |= set(number_forms.arabizi_number_forms())
    collisions = [w for w in ALLOW_ARABIC if w in forms]
    assert not collisions, collisions


# ------------------------------------------------------------ the four reviewer examples


def test_two_hundred_in_sentence():
    sentence = "عدد الصفقات المعرضة للخطر مائتان"
    assert is_number_word("مائتان")
    assert "number_word" in word_problems(sentence)


def test_three_hundred_one_word():
    assert is_number_word("ثلاثمائة")
    assert "number_word" in word_problems(f"{AR_CARRIER} ثلاثمائة")


def test_one_day_accusative():
    sentence = "يتطلب الإجراء يوما واحدا"
    assert is_number_word("واحدا")
    assert not is_number_word("يوما")
    assert not is_number_word("يتطلب") and not is_number_word("الإجراء")
    assert word_problems(sentence) == ["number_word"]


def test_stacked_proclitics():
    assert is_number_word("وبثلاثة")
    assert "number_word" in word_problems(f"{AR_CARRIER} وبثلاثة")


def test_duals_generated_from_counted_nouns():
    nouns = [n for n in lexicon.COUNTED_NOUNS if any("؀" <= ch <= "ۿ" for ch in n)]
    assert len(nouns) > 30
    for noun in nouns:
        duals = [noun + "ان", noun + "ين"]
        if noun.endswith("ه"):
            duals += [noun[:-1] + "تان", noun[:-1] + "تين"]
        for dual in duals:
            for form in [dual, "ب" + dual, "وال" + dual, "لل" + dual]:
                assert is_number_word(form), (noun, form)
    for word in ("يومين", "مرحلتين", "جلستان", "شهرين", "اسبوعين", "ساعتين", "ويومين", "بملفين"):
        assert is_number_word(word), word
    assert not is_number_word("يوم") and not is_number_word("مرحلة")


def test_arabic_one_is_always_a_numeral():
    for phrase in ("صفقة واحدة", "مارشي وحدة", "wahed", "أحد الملفات", "احدى الصفقات", "واحدا", "وواحد", "بواحد"):
        assert "number_word" in word_problems(phrase), phrase


def test_arabizi_digits_are_not_this_functions_job():
    assert not is_number_word("wa7ed")  # rejected by the digit rule, not here


# ------------------------------------------------------------ allow-list side


@pytest.mark.parametrize("word", ALLOW_ARABIC)
def test_allow_list_word_is_accepted(word):
    assert word_problems(word) == []
    assert not is_number_word(word)


@pytest.mark.parametrize("entry", sorted({a for s in lexicon.ARABIC_STEMS for a in s.allow}))
def test_every_allow_list_prefix_is_accepted_on_its_own_word(entry):
    assert not is_number_word(entry), entry
    assert not is_number_word("ال" + entry), entry


@pytest.mark.parametrize("sentence", ALLOW_SENTENCES)
def test_ordinary_sentences_are_accepted(sentence):
    assert word_problems(sentence) == []


def test_stems_still_catch_near_allow_words():
    # the allow-list keeps one word, not the whole stem
    for word in ("ثلاثة", "اربعة", "اثنان", "ثمانية", "مائة", "الثلاثون", "الأربعون"):
        assert is_number_word(word), word


def test_measure_over_rejection_on_ordinary_vocabulary():
    ordinary = (
        "الصفقة العرض المناقصة اللجنة الإجراء الخطر المعرضة الأجل التمديد التقييم الفتح المشروع الملف المتعهد "
        "الإدارة المالية الاجتماع الرئيس القرار التوقيع الطلب الشراء المورد الضمان التنفيذ العقد المراقبة المصلحة "
        "الحالة الوثائق الموعد المرحلة الانتهاء التحليل المتابعة والتقرير مشروع عاجل النتيجة الأهمية المخاطر "
        "الاسبوع الشهر المسؤول المدير العام الوزارة الميزانية الاعتمادات الشركة المقاول التسليم الدفع"
    ).split()
    caught = _caught(ordinary)
    print(f"\n[over-rejection] {len(caught)} of {len(ordinary)} ordinary Arabic words caught: {caught}")
    assert len(caught) <= 3


# ------------------------------------------------------------ counting articles


def test_un_seul_marche_supplementaire_is_rejected():
    assert "count_article" in word_problems("Il reste un seul marché supplémentaire")


def test_une_semaine_is_rejected():
    assert "count_article" in word_problems("Délai restant : une semaine")


def test_une_before_non_counted_noun_is_accepted():
    assert word_problems("Voici une synthèse des marchés suivis") == []
    assert word_problems("C'est un résumé") == []
    assert word_problems("Il y a une raison") == []


@pytest.mark.parametrize("noun", sorted(lexicon.COUNTED_NOUNS))
def test_count_article_rejected_before_counted_noun(noun):
    assert "count_article" in word_problems(f"voici un {noun}")
    assert "count_article" in word_problems(f"voici une très {noun}")  # within two words


@pytest.mark.parametrize("adjacent", sorted(lexicon.COUNT_ADJACENT))
def test_count_article_rejected_next_to_adjacent_word(adjacent):
    assert "count_article" in word_problems(f"voici un {adjacent}")
    assert "count_article" in word_problems(f"voici {adjacent} une")


def test_count_article_not_three_words_away():
    assert word_problems("voici une belle grande synthèse jour") == []


def test_punctuation_and_other_gaps_end_the_look_ahead():
    assert "count_article" in word_problems("une semaine")
    assert "count_article" in word_problems("une semaine")
    assert "count_article" in word_problems("une semaine")
    assert "count_article" in word_problems("une\nsemaine")
    assert "count_article" not in word_problems("une, semaine")
    assert "count_article" not in word_problems("une. semaine")


def test_word_split_reduces_l_une_and_d_un():
    assert "count_article" in word_problems("l'une des offres")  # une .. des offres: `offres` two words away
    assert "count_article" in word_problems("d'un seul dossier")


def test_english_count_article():
    for text in ("one week", "only one file", "one more tender"):
        assert "count_article" in word_problems(text), text
    assert word_problems("a summary of the list") == []


def test_a_and_an_count_only_before_english_count_words():
    # `a` is the French verb "avoir": it counts only next to an English count word
    for text in ("il a retard", "le marché a pris du retard", "a seule"):
        assert "count_article" not in word_problems(text), text
    assert word_problems("il a retard") == []
    assert word_problems("le marché a pris du retard") == []
    assert "count_article" in word_problems("le lot a un retard")
    for text in ("a day", "an hour", "a single file", "an extra step"):
        assert "count_article" in word_problems(text), text


def test_accented_a_is_not_an_article():
    assert word_problems("bloqué à l'étape") == []
    assert word_problems("mis à jour") == []
    assert word_problems("rendu à seule fin") == []
    assert word_problems("à un jour") != [] and "count_article" in word_problems("à un jour")  # `un` still counts


KNOWN_OVER_REJECTIONS = ["وحدة", "الاثنين", "الأحد", "ثانية", "ستون", "بسته", "الأولية", "نص", "النص", "مرة"]


@pytest.mark.parametrize("word", KNOWN_OVER_REJECTIONS)
def test_known_over_rejection_is_still_rejected(word):
    """Ordinary Arabic words the stems catch today (unit, Monday, Sunday, second, column, parcel, preliminary,
    text, text, once). Accepted over-rejection: if this starts failing, the behaviour changed on purpose or by accident."""
    assert "number_word" in word_problems(word)


# ------------------------------------------------------------ vague quantifiers


@pytest.mark.parametrize("entry", sorted(lexicon.VAGUE_QUANTIFIERS | lexicon.VAGUE_BIGRAMS))
def test_vague_quantifier_rejected(entry):
    carrier = AR_CARRIER if any("؀" <= ch <= "ۿ" for ch in entry) else FR_CARRIER
    assert "vague_quantity" in word_problems(f"{carrier} {entry}")


def test_vague_quantifier_with_proclitic_and_ending():
    for word in ("وبعض", "ببعض", "العديد", "والعديد", "كثيرا", "قليلا", "فبرشا"):
        assert "vague_quantity" in word_problems(word), word


def test_chaque_before_counted_noun():
    assert "vague_quantity" in word_problems("chaque marché")
    assert "vague_quantity" in word_problems("chaque jour ouvrable")
    assert "vague_quantity" in word_problems("chaque grand marché")  # counted noun within two words
    assert "vague_quantity" in word_problems("كل يوم")
    assert "vague_quantity" in word_problems("لكل ملف")
    assert word_problems("chaque fois que") == []
    assert word_problems("chaque semaine") != []


def test_pour_cent_and_bigrams():
    assert "number_word" in word_problems("pour cent")
    assert "number_word" in word_problems("per cent")
    assert "number_word" in word_problems("في المائة")
    assert "vague_quantity" in word_problems("la plupart des dossiers")
    assert "vague_quantity" in word_problems("حتى واحد")


# ------------------------------------------------------------ measured claims, units, signs


@pytest.mark.parametrize("entry", sorted(lexicon.MEASURED_WORDS))
def test_measured_claim_is_rejected(entry):
    carrier = AR_CARRIER if any("؀" <= ch <= "ۿ" for ch in entry) else FR_CARRIER
    assert "measured_claim" in word_problems(f"{carrier} {entry}")


def test_measured_claim_spellings():
    for text in ("le risque est mesuré", "risque constatée", "valeur RÉELLE", "خطر مؤكد", "الخطر الفعلي"):
        assert "measured_claim" in word_problems(text), text


def test_unit_and_sign_helpers():
    for word in ("jours", "Semaines", "dt", "TND", "يوما", "الأيام", "mille", "الف"):
        assert is_unit_word(word), word
    for word in ("synthèse", "dossier", "complet"):
        assert not is_unit_word(word), word
    for word in ("moins", "Négatif", "سالب", "ناقص"):
        assert is_sign_word(word), word
    assert not is_sign_word("plus")


def test_language_argument_of_is_number_word():
    assert is_number_word("trois", "fr") and not is_number_word("trois", "en")
    assert is_number_word("three", "en") and not is_number_word("three", "fr")
    assert is_number_word("ثلاثة", "ar") and is_number_word("ثلاثة", "aeb")
    assert not is_number_word("ثلاثة", "fr")
    assert is_number_word("wahed", "arabizi") and not is_number_word("wahed", "fr")
    with pytest.raises(ValueError):
        is_number_word("trois", "ja")


# ------------------------------------------------------------ rulings of the spec audit
# The lists below are written by hand and do not read lexicon.py: deleting a lexicon entry must fail a test.

CYR_E = "\u0435"  # Cyrillic small ie
CYR_S = "\u0455"  # Cyrillic small dze
CYR_I = "\u0456"  # Cyrillic small byelorussian-ukrainian i
LOOKALIKES = [f"d{CYR_E}ux", f"troi{CYR_S}", f"s{CYR_E}ul", f"v{CYR_I}ngt", f"m{CYR_I}lle"]


@pytest.mark.parametrize("word", LOOKALIKES)
def test_mixed_script_word_is_a_quantity_problem(word):
    assert "number_word" in word_problems(f"voici {word}")
    assert "number_word" in word_problems(word.upper())


def test_lookalike_letters_are_folded_before_the_lookup():
    assert is_number_word(f"d{CYR_E}ux") and is_number_word(f"troi{CYR_S}")
    assert is_number_word(f"{CYR_S}{CYR_I}\u0445")  # all Cyrillic, reads "six"
    assert is_number_word("\u03c4\u03b5\u03b7")  # all Greek, reads "ten"
    assert is_number_word("tr\u03bfis") and is_number_word("\u0501eux")
    assert "number_word" in word_problems(f"{CYR_S}{CYR_I}\u0445")
    assert normalise_latin(f"d{CYR_E}ux") == "deux"
    assert "count_article" in word_problems(f"un s{CYR_E}ul march\u00e9")
    assert "number_word" in word_problems("\ufe9b\ufedd\ufe8d\ufe9b\ufe94")  # presentation forms of ثلاثة


@pytest.mark.parametrize("text", ["tr-ois", "de'ux", "t.r.o.i.s", "tr\u00adois", "t\u200broi\u200bs", "tr\u2011ois", "d\u2019e\u2019ux"])
def test_word_split_by_joiners_is_checked_joined(text):
    assert "number_word" in word_problems(text)


def test_joined_check_covers_other_quantity_lists():
    assert "vague_quantity" in word_problems("beau-coup")
    assert "measured_claim" in word_problems("simu-lé")
    assert "number_word" in word_problems("ثلا\u200cثة")


@pytest.mark.parametrize("text", ["l'un", "aujourd'hui", "c'est-à-dire", "d'eux", "peut-être", "après-midi", "est-ce que",
                                  "n'importe", "S.A.R.L", "M. Dupont", "etc.", "j'ai", "qu'il", "s'il"])
def test_legitimate_joined_words_stay_clean(text):
    assert word_problems(text) == []


def test_quatre_vingts_is_a_number_word_by_its_parts():
    assert "number_word" in word_problems("quatre-vingts")
    assert "count_article" in word_problems("l'un des lots")


NEW_ARABIC_NUMBERS = [
    "مرة", "مرتين", "مرتان", "ربعها", "جوج", "ثنين", "ثنان", "ستاش", "تناش", "تمنية", "تمانين", "بضع", "نص",
    "فاصلة", "ثنائي", "بمرتين", "والنصف", "ثلثها", "ثنائية",
]


@pytest.mark.parametrize("word", NEW_ARABIC_NUMBERS)
def test_arabic_and_tunisian_forms_added_by_the_audit(word):
    assert "number_word" in word_problems(f"{AR_CARRIER} {word}")


def test_arabic_single_is_count_adjacent():
    assert "count_article" in word_problems("الملف الوحيد")
    assert "count_article" in word_problems("صفقة وحيدة")
    assert "count_article" in word_problems("وحيد ملف")
    assert word_problems(AR_CARRIER) == []


ARABIZI_NEW = [
    "jouj", "jouz", "juj", "thalatha", "thelatha", "arbea", "echra", "hdhech", "hdech", "hdach", "tnach", "tnash",
    "thnach", "sittach", "tsaatach", "sabeen", "miyya", "mit", "miet", "elf", "alef", "alfein", "milyoun", "nus",
    "talt", "thulth", "rubaa", "roubaa", "khoms", "ahad", "ehda", "wahid", "ahed",
]


@pytest.mark.parametrize("word", ARABIZI_NEW)
def test_arabizi_spellings_added_by_the_audit(word):
    assert "number_word" in word_problems(f"{FR_CARRIER} {word}")
    assert is_number_word(word, "arabizi")


def test_nos_stays_excluded():
    assert word_problems("nos marchés suivis") == []
    assert word_problems("tes dossiers") == []


# literal expectations per rule: count-adjacent words next to a counting article
COUNT_ADJACENT_EXPECTED = [
    "seul", "seule", "seuls", "seules", "unique", "uniques", "supplementaire", "supplémentaire", "autre", "autres",
    "premier", "première", "dernier", "dernière", "demi", "quart", "moitié", "tiers", "double", "triple", "dizaine",
    "douzaine", "vingtaine", "centaine", "millier", "plusieurs", "quelques", "plupart", "majorité", "minorité",
    "single", "only", "more", "other", "extra",
]


@pytest.mark.parametrize("word", COUNT_ADJACENT_EXPECTED)
def test_literal_count_adjacent_words(word):
    assert "count_article" in word_problems(f"voici un {word}")
    assert "count_article" in word_problems(f"voici {word} une")


VAGUE_EXPECTED = [
    "plusieurs", "quelques", "quelque", "aucun", "aucune", "nul", "nulle", "tous", "toutes", "chacun", "chacune",
    "nombreux", "nombreuses", "majorité", "minorité", "plupart", "several", "few", "many", "most", "none", "all",
    "every", "each", "beaucoup", "peu", "tout", "toute",
    "عدة", "عديد", "العديد", "بعض", "معظم", "أغلب", "أغلبية", "أقلية", "جميع", "كافة", "الكل", "كثير", "قليل", "برشا",
    "شوية", "بضع", "barcha", "chwaya",
]


@pytest.mark.parametrize("word", VAGUE_EXPECTED)
def test_literal_vague_quantifiers(word):
    carrier = AR_CARRIER if any("؀" <= ch <= "ۿ" for ch in word) else FR_CARRIER
    assert "vague_quantity" in word_problems(f"{carrier} {word}")


def test_literal_vague_bigrams_and_collectives():
    for text in ("bon nombre de dossiers", "la totalité des lots", "l'ensemble des marchés", "la plupart des lots",
                 "la majorité des offres", "حتى واحد"):
        assert "vague_quantity" in word_problems(text), text
    assert word_problems("nous travaillons ensemble") == []


AINE_PREFIXES = ["diz", "douz", "onz", "treiz", "quatorz", "quinz", "seiz", "vingt", "trent", "quarant", "cinquant",
                 "soixant", "septant", "huitant", "octant", "nonant", "cent", "neuv", "huit"]


@pytest.mark.parametrize("prefix", AINE_PREFIXES)
def test_every_aine_noun_built_from_a_number_is_a_number_word(prefix):
    for form in (prefix + "aine", prefix + "aines"):
        assert "number_word" in word_problems(f"voici {form}"), form


@pytest.mark.parametrize("word", ["couple", "couples", "paire", "paires", "trio", "trios", "pourcent", "pourcents"])
def test_collective_counts_are_number_words(word):
    assert "number_word" in word_problems(f"voici {word}")


def test_unite_as_a_count():
    assert "count_article" in word_problems("voici une unité")
    assert "vague_quantity" in word_problems("chaque unité")
    assert is_unit_word("unités") and is_unit_word("unité")


MEASURED_EXPECTED = [
    "mesuré", "mesurée", "mesurés", "constaté", "constatée", "constatés", "constatées", "observé", "observés",
    "certain", "certaine", "certains", "réel", "réelle", "réels", "measured", "simulé", "simulée", "simulés",
    "simulées", "avéré", "avérée", "avérés", "avérées",
    "مؤكد", "مؤكدة", "مقاس", "فعلي", "فعلية", "حقيقي", "حقيقية", "محاكاة", "ثابت", "ثابتة", "قياس",
]


@pytest.mark.parametrize("word", MEASURED_EXPECTED)
def test_literal_measured_words(word):
    carrier = AR_CARRIER if any("؀" <= ch <= "ۿ" for ch in word) else FR_CARRIER
    assert "measured_claim" in word_problems(f"{carrier} {word}")


NATURE_OF_RISK_SENTENCES = [
    "Ces risques sont avérés.",
    "Ces risques sont confirmés et non simulés.",
    "Ces risques ne sont pas simulés.",
    "Ces risques sont simulés.",
    "Ces risques sont constatés.",
    "هذه المخاطر ثابتة وليست محاكاة.",
    "هذه المخاطر مؤكدة.",
    "هذه المخاطر حقيقية.",
]


@pytest.mark.parametrize("sentence", NATURE_OF_RISK_SENTENCES)
def test_claims_about_the_nature_of_a_risk_are_rejected(sentence):
    assert "measured_claim" in word_problems(sentence)


def test_confirmed_only_counts_next_to_a_risk_word():
    assert "measured_claim" in word_problems("Le risque est confirmé")
    assert "measured_claim" in word_problems("Ces risques sont confirmés")
    assert word_problems("Il faut confirmer ce point") == []
