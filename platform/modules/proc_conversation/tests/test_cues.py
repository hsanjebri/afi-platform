"""Number classification and cue lexicon: every number is classified once, only cued references leave read_cues."""
import itertools

import pytest

from modules.proc_conversation.contract import is_amount, mentions, read_cues

EASTERN = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


@pytest.mark.parametrize("question", [
    "ce même marché", "même marché", "ce marché", "cet appel d'offres", "cet AO", "Et ce lot ?", "celui-ci", "celui-là",
    "le même", "نفس الصفقة", "الصفقة نفسها", "هذه الصفقة", "هذا الطلب", "هاذي الصفقة", "الصفقة هاذي", "هاك الصفقة",
    "nafs el sa9a", "nafs el safka", "nafs essafka", "nafs el safqa", "hedhi el safka", "el safka hedhi",
    "لنفس الصفقة", "وهذه الصفقة", "بهذه الصفقة",
])
def test_tender_anaphora(question):
    assert read_cues(question).tender_anaphora


@pytest.mark.parametrize("question", [
    "cet article", "ce même article", "le même article", "هذا الفصل", "نفس الفصل", "الفصل نفسه", "nafs el fasl",
    "hedha el fasl", "لنفس الفصل",
])
def test_article_anaphora(question):
    assert read_cues(question).article_anaphora


@pytest.mark.parametrize("question", [
    "marché public", "le mémoire", "le marché 12", "la procédure", "Que dit l'article ?", "cette année", "الصفقة 12",
    "marche",
])
def test_look_alikes_do_not_trigger_anaphora(question):
    cues = read_cues(question)
    assert not cues.tender_anaphora
    assert not cues.article_anaphora


@pytest.mark.parametrize("question", [
    "Non, 15", "pardon, le marché 15", "لا، الصفقة 15", "la, el safka 15", "la2 el safka 15", "Le, marché 15",
    "Je voulais dire le marché 15", "je parlais de la 15", "plutôt 20 jours", "Pas celui-là", "قصدي الصفقة 15",
    "أقصد الصفقة 15", "كنت أقصد الصفقة 15", "بل الصفقة 15", "el safka 9asdi 15", "n9sod safka 15", "Non",
])
def test_correction(question):
    assert read_cues(question).correction


@pytest.mark.parametrize("question", [
    "la procédure", "Le marché 12", "Nonobstant ce point", "La liste", "latence", "bla bla", "il est plutard",
])
def test_not_a_correction(question):
    assert not read_cues(question).correction


def test_arabic_la_at_start_always_corrects():
    """Documented: « لا » at the start is a correction whatever follows."""
    assert read_cues("لا يوجد مبلغ").correction


@pytest.mark.parametrize("question", [
    "Et pour le lot 2 ?", "et", "و الصفقة 15", "وبالنسبة للصفقة 15", "وماذا عن الصفقة", "وما هي المدة", "وفيما يخص ذلك",
    "ونفس الصفقة", "وهذه الصفقة", "w el safka 15", "Ou bien le marché 15", "Aussi pour 15", "Ensuite le marché 15",
    "  « Et ce marché",
])
def test_continuation(question):
    assert read_cues(question).continuation


@pytest.mark.parametrize("question", ["état du marché 15", "Quel est le marché", "wallah", "etat", "ومحمد", "ماذا"])
def test_not_a_continuation(question):
    assert not read_cues(question).continuation


@pytest.mark.parametrize("question, language", [
    ("en arabe s'il vous plait", "ar"), ("réponds en français", "fr"), ("en francais", "fr"), ("en tunisien", "aeb"),
    ("جاوب بالعربية", "ar"), ("بالعربي", "ar"), ("بالفرنسية", "fr"), ("بالفرنساوي", "fr"), ("بالتونسي", "aeb"),
    ("bel 3arbi", "ar"), ("bil 3arbi", "ar"), ("bel fransi", "fr"), ("bel francais", "fr"), ("bel tounsi", "aeb"),
    ("en arabe puis en français", "fr"), ("que dit l'article 50", None),
])
def test_language(question, language):
    assert read_cues(question).language == language


@pytest.mark.parametrize("question, tenders, lot", [
    ("marché 12", (12,), None), ("marché n° 12", (12,), None), ("Marche no 12", (12,), None),
    ("AO 12.2", (12,), 2), ("AO 12/2", (12,), 2), ("appel d'offres 7", (7,), None), ("appels d'offre numéro 7", (7,), None),
    ("safka 15", (15,), None), ("safqa 15", (15,), None), ("sa9a 15", (15,), None), ("sfa9a 15", (15,), None),
    ("el safka 15", (15,), None), ("صفقة ١٥", (15,), None), ("الصفقة رقم 15", (15,), None),
    ("طلب العروض 15", (15,), None), ("طلب عروض عدد 15", (15,), None), ("للصفقة 15", (15,), None),
    ("marché 12 et marché 15", (12, 15), None), ("marché 12 lot 2", (12,), 2), ("marché 9999", (9999,), None),
])
def test_tender_runs(question, tenders, lot):
    cues = read_cues(question)
    assert cues.tenders == tenders and cues.lot == lot
    assert not cues.has_bare and not cues.has_amount


@pytest.mark.parametrize("question", ["marché 10000", "marché 0", "marché public 12", "12"])
def test_not_a_tender_run(question):
    assert not read_cues(question).tenders


@pytest.mark.parametrize("question, lot", [
    ("lot 2", 2), ("القسط 2", 2), ("قسط ٢", 2), ("9ist 2", 2), ("qist 2", 2), ("lot n° 3", 3), ("lot 99", 99),
])
def test_lot_runs(question, lot):
    cues = read_cues(question)
    assert cues.lot == lot and cues.lot_only and not cues.tenders and not cues.has_bare


def test_lot_out_of_bounds_is_bare():
    cues = read_cues("lot 100")
    assert cues.lot is None and cues.has_bare


def test_slash_without_cue_is_bare_not_a_tender():
    cues = read_cues("12/2")
    assert cues.has_bare and not cues.tenders and cues.lot is None


@pytest.mark.parametrize("question, days", [
    ("20 jours", (20,)), ("1 jour", (1,)), ("٢٠ يوما", (20,)), ("20 يوم", (20,)), ("30 nhar", (30,)), ("5 iyem", (5,)),
    ("5 ayam", (5,)), ("10 أيام", (10,)), ("10 ايام", (10,)), ("20j", (20,)), ("20 j", (20,)), ("3650 jours", (3650,)),
    ("0 jour", (0,)), ("20 jours ou 30 jours", (20, 30)),
])
def test_days_runs(question, days):
    cues = read_cues(question)
    assert cues.days == days and not cues.has_bare and not cues.has_amount


def test_days_out_of_bounds_is_bare():
    assert read_cues("3651 jours").has_bare


def test_tender_and_days_in_one_question():
    cues = read_cues("Non, marché 15, pour 20 jours")
    assert cues.correction and cues.tenders == (15,) and cues.days == (20,) and not cues.has_bare


@pytest.mark.parametrize("question", [
    "Non, le marché 5000 DT.", "marché 5000 dinars", "الصفقة 5000 دينار", "el safka 5000 dt", "lot 50 dt",
    "article 50 dt", "5000dt", "5000 د.ت", "marché 12 mille", "dt 5000",
])
def test_currency_wins_over_tender_cue(question):
    cues = read_cues(question)
    assert cues.has_amount
    assert not cues.tenders and cues.lot is None and not cues.days and not cues.articles and not cues.has_bare


@pytest.mark.parametrize("question, articles", [
    ("l'article 50", ("50",)), ("art. 50 bis", ("50 bis",)), ("article n° 12", ("12",)), ("الفصل 50", ("50",)),
    ("المادة 50", ("50",)), ("الفصل 50 مكرر", ("50 bis",)), ("el fasl 50", ("50",)), ("fasl 50", ("50",)),
    ("فصل ٥٠", ("50",)), ("art 7", ("7",)), ("article 50.2", ("50.2",)), ("article 12 ter", ("12 ter",)),
])
def test_article_numbers_are_references(question, articles):
    cues = read_cues(question)
    assert cues.articles == articles and not cues.has_bare and not cues.tenders and not cues.has_amount


def test_article_with_no_key_is_never_bare():
    cues = read_cues("article 12345")
    assert cues.articles == () and not cues.has_bare


@pytest.mark.parametrize("question", ["9asdi", "3la", "7aja", "5dma", "la2", "n9sod", "9asdi el safka", "a5b"])
def test_digits_inside_words_are_letters(question):
    cues = read_cues(question)
    assert not cues.has_bare and not cues.has_amount and not cues.days and not cues.tenders
    assert not any(mentions(question, v) for v in range(0, 100))


def test_unit_attached_to_digits_is_a_number_run():
    assert is_amount("5000dt", 5000) and mentions("5000dt", 5000)
    assert read_cues("20j").days == (20,) and mentions("20j", 20)
    assert not mentions("5000dinars", 5000)  # more letters than one unit word: letters


def test_in_word_digits_do_not_hide_a_real_amount():
    cues = read_cues("9asdi 300 000 dt")
    assert cues.has_amount and not cues.tenders


def _amount_forms():
    values = (1, 15, 500, 5000, 9999, 12500, 300000)
    words = ("DT", "TND", "dinars", "د.ت", "دينار", "ألف", "mille", "alf", "malyoun", "euros", "euro", "EUR", "USD",
             "dollars", "$", "€", "£", "hors taxes", "hors tva", "toutes taxes", "tdn", "dnr", "d.t", "D T", "dinnar",
             "dinar", "dnanir", "dinaar", "دنانير", "دينارات", "mil", "alef", "alaf", "laf", "milliers", "آلاف", "الف",
             "مليون", "ملايين", "en dinars", "dinars tunisiens", "(TND)", "Tunisian dinars", "in dinars", "دينار تونسي",
             "بالدينار", "للدينار", "والدينار", "بالدنانير", "بالدينار التونسي", "دينارا")
    for value in values:
        plain = str(value)
        grouped = f"{value:,}"
        writings = {plain, grouped.replace(",", " "), grouped.replace(",", " "), grouped.replace(",", "."),
                    f"{value},5"}
        for writing in writings:
            for word in words:
                yield f"{writing} {word}"
                yield f"{word} {writing}"
                yield f"{writing}{word}" if word == "DT" else f"{writing} {word}"
            if writing != plain:
                yield writing  # grouped or decimal runs are amounts even without a word


CUES_BEFORE = ("marché ", "lot ", "article ", "l'article ", "الصفقة ", "القسط ", "الفصل ", "el safka ", "safka ",
               "sa9a ", "ao ", "el fasl ", "marché n° ", "")
PREFIXES = ("", "Non, ", "و ", "la, ")


def _generated():
    forms = list(dict.fromkeys(_amount_forms()))
    for form in forms:
        for cue in CUES_BEFORE:
            for text in (form, form.translate(EASTERN)):
                yield f"{cue}{text}"
    for form in forms[::7]:
        for prefix, cue in itertools.product(PREFIXES, CUES_BEFORE):
            yield f"{prefix}{cue}{form}"


def test_amount_forms_are_never_references():
    seen = 0
    for question in _generated():
        cues = read_cues(question)
        assert cues.tenders == () and cues.lot is None and cues.days == () and cues.articles == (), question
        assert cues.has_amount, question
        assert not cues.has_bare, question
        digits = [v for v in (1, 15, 500, 5000, 9999, 12500, 300000) if is_amount(question, v)]
        assert digits, question
        seen += 1
    assert seen > 5000


@pytest.mark.parametrize("question", [
    "Non, marché 5000 euros", "non marché 5000 hors taxes", "marché 5000 dnr", "marché 5000 USD", "marché 5000 $",
    "marché $ 5000", "marché 5000 tdn", "marché 5000 d.t", "marché 5000 D T", "marché 5000 dinnar", "marché 5 mil",
    "marché 5 alef", "marché 5 alaf", "marché 5 laf", "marché 5000 £", "marché 5000 hors tva",
    "marché 5000 toutes taxes", "marché 5 milliers", "marché 5 آلاف", "marché 5 مليون",
])
def test_unlisted_currency_words_are_amounts(question):
    cues = read_cues(question)
    assert cues.has_amount and not cues.has_bare
    assert cues.tenders == () and cues.lot is None and cues.days == () and cues.articles == ()


@pytest.mark.parametrize("question, tenders", [
    ("marché 12", (12,)), ("le marché 12 est-il en retard ?", (12,)), ("marché 12, lot 2", (12,)),
    ("marché 12 pour 20 jours", (12,)), ("marché 12 dinars", ()),
])
def test_legitimate_references_survive_wider_amounts(question, tenders):
    assert read_cues(question).tenders == tenders


def test_fresh_turn_tender_and_amount_same_number():
    cues = read_cues("marché 12 pour 12 DT")
    assert cues.tenders == (12,) and cues.has_amount and not cues.has_bare
    assert is_amount("marché 12 pour 12 DT", 12)


@pytest.mark.parametrize("question", ["Et le même article ?", "Et pour le même article, que dit-il ?",
                                      "le même art. 5", "le même fasl"])
def test_same_article_is_not_tender_anaphora(question):
    cues = read_cues(question)
    assert cues.article_anaphora and not cues.tender_anaphora


def test_amount_word_is_not_shared_between_runs():
    cues = read_cues("marché 5 dt, 12 jours")
    assert cues.days == (12,) and cues.has_amount and cues.tenders == ()


def test_amount_without_word_but_decimal_or_grouped():
    for question in ("Non, 5 000", "Non, 1,5", "Non, 300.000", "Non, 12.5"):
        cues = read_cues(question)
        assert cues.has_amount and not cues.has_bare and not cues.tenders


@pytest.mark.parametrize("question, value, expected", [
    ("marché 12", 12, True), ("dans 20 jours", 20, True), ("Non, le 15", 15, True), ("Non, 5000 DT", 5000, True),
    ("صفقة ١٥", 15, True), ("٢٠ يوما", 20, True), ("300 000 dt", 300000, True), ("1,5 dt", 1, True),
    ("marché 12", 13, False), ("la2", 2, False), ("9asdi", 9, False), ("Non", 12, False), ("lot 2", 12, False),
])
def test_mentions_any_class(question, value, expected):
    assert mentions(question, value) is expected


def test_is_amount_only_for_amount_runs():
    assert is_amount("Non, le marché 5000 DT.", 5000)
    assert not is_amount("marché 5000", 5000)
    assert not is_amount("Non, 5000", 5000)
    assert not is_amount("marché 12 et 5000 dt", 12)


@pytest.mark.parametrize("question", ["Non, le 15", "Non, 5000", "Et en 2026 ?", "pardon 12/2", "plutôt 15"])
def test_bare_numbers_are_flagged_not_returned(question):
    cues = read_cues(question)
    assert cues.has_bare and not cues.has_amount
    assert cues.tenders == () and cues.lot is None and cues.days == () and cues.articles == ()


def test_no_amount_or_bare_value_in_any_output():
    cues = read_cues("marché 12 pour 5000 DT, lot 77 et 4242 puis le 15")
    assert cues.tenders == (12,) and cues.lot == 77 and cues.has_amount and cues.has_bare
    leaked = {5000, 4242, 15}
    carried = set(cues.tenders) | set(cues.days) | ({cues.lot} if cues.lot else set())
    assert not leaked & carried
    assert not any(str(v) in repr(cues.model_dump()) for v in leaked)


def test_issue_turns_fr_ar():
    fr = read_cues("Et pour ce même marché, que dit l'article 50 ?")
    assert fr.tender_anaphora and fr.continuation and fr.articles == ("50",) and not fr.has_bare
    ar = read_cues("وبالنسبة لنفس الصفقة، ماذا يقول الفصل 50؟")
    assert ar.tender_anaphora and ar.continuation and ar.articles == ("50",) and not ar.has_bare
    first = read_cues("Quel est l'état du marché 12 ?")
    assert first.tenders == (12,) and not first.tender_anaphora and not first.correction
    fix = read_cues("Non, marché 15")
    assert fix.correction and fix.tenders == (15,) and not fix.has_bare
    ar_fix = read_cues("لا، الصفقة 15")
    assert ar_fix.correction and ar_fix.tenders == (15,)
    ta = read_cues("la, 9asdi el safka 15")
    assert ta.correction and ta.tenders == (15,) and not ta.has_amount and not ta.has_bare


def test_eastern_digits_in_every_class():
    assert read_cues("الصفقة ١٥").tenders == (15,)
    assert read_cues("الفصل ٥٠").articles == ("50",)
    assert read_cues("٣٠ يوم").days == (30,)
    assert read_cues("القسط ٣").lot == 3
    assert read_cues("٥٠٠٠ دينار").has_amount


# ---- percentages are their own class (#159) ---------------------------------------------------------------------
@pytest.mark.parametrize("question", [
    "Et réalisé à 40 %, 65 % du délai ?", "réalisé à 40,5 %", "40% du délai", "40 pour cent", "40 pourcents",
    "٤٠ ٪ منجزة", "منجزة بنسبة 40 بالمائة", "65 في المائة من الأجل", "40 بالمئة",
])
def test_a_percentage_is_neither_an_amount_nor_a_bare_number(question):
    c = read_cues(question)
    assert (c.has_percent, c.has_amount, c.has_bare) == (True, False, False)
    assert c.days == () and c.tenders == ()


def test_percent_beside_other_numbers_keeps_their_classes():
    c = read_cues("le marché 15, réalisé à 40 %, 20 jours, 5 000 dt")
    assert c.has_percent and c.has_amount and c.tenders == (15,) and c.days == (20,) and not c.has_bare


def test_a_number_without_percent_sign_stays_bare():
    c = read_cues("Et pour 40 ?")
    assert (c.has_percent, c.has_bare) == (False, True)


@pytest.mark.parametrize("question", [
    "marché 5000 dinars tunisiens", "marché 5000 en dinars", "marché 5000 (TND)", "marché 5000 d'euros",
    "الصفقة 5000 دينار تونسي", "الصفقة 5000 بال دينار", "القسط 300 دينار تونسية",
    "الصفقة 5000 بالدينار", "الصفقة 5000 بالدينار التونسي", "الصفقة 5000 دينارا", "الصفقة بـ5000 دينار",
    "الصفقة 5000 للدينار", "الصفقة 5000 والدنانير", "الصفقة 5000 بد.ت", "الصفقة 5000 بدينار", "القسط 300 بالدنانير",
])
def test_currency_after_filler_words_is_an_amount_fr_ar(question):
    cues = read_cues(question)
    assert cues.has_amount and not cues.has_bare
    assert cues.tenders == () and cues.lot is None and cues.days == ()


def test_filler_window_keeps_references_fr():
    assert read_cues("AO 12 et 5000 DT").tenders == (12,) and read_cues("AO 12 et 5000 DT").has_amount
    assert read_cues("marché 12, lot 2").tenders == (12,) and read_cues("marché 12, lot 2").lot == 2


@pytest.mark.parametrize("question", [
    "marché 12, 5 % de 3 000 dinars", "marché 12, 3 000 dinars de 5 %", "tender 12, 5 % of 3,000 dinars",
    "الصفقة 12 ، 5 % من 3000 دينار",
])
def test_percent_and_currency_amount_in_one_question_keep_their_own_classes(question):
    c = read_cues(question)
    assert c.has_percent and c.has_amount and not c.has_bare
    assert c.tenders == (12,) and c.days == ()
