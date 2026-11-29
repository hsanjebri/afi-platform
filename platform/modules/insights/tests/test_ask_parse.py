from datetime import date

import pytest

from modules.insights import ask_vocab
from modules.insights.ask_parse import Parsed, Vocabulary, parse
from modules.insights.ask_text import term, tokens
from modules.insights.contract import GovernorateRef, ZoneRef

AS_OF = date(2026, 11, 29)
SFAX, BEJA, TUNIS = 20, 5, 1
G1 = GovernorateRef(code=SFAX, fr="Sfax", ar="صفاقس")
G2 = GovernorateRef(code=TUNIS, fr="Tunis", ar="تونس")
HAY_NOUR_SFAX = ZoneRef(zone="حي النور", governorate=G1, governorate_text=None)
HAY_NOUR_TUNIS = ZoneRef(zone="حي النور", governorate=G2, governorate_text=None)
PLAIN_ZONE = ZoneRef(zone="حي الزهور", governorate=G1, governorate_text=None)
SFAX_ZONE = ZoneRef(zone="Sfax", governorate=None, governorate_text="unresolved")
VOCAB = Vocabulary(
    governorates=(
        (term("Sfax"), SFAX), (term("صفاقس"), SFAX), (term("Béja"), BEJA), (term("Beja"), BEJA),
        (term("باجة"), BEJA), (term("Tunis"), TUNIS), (term("تونس"), TUNIS), (term("Sidi Bouzid"), 18),
    ),
    zones=(
        (term("حي النور"), HAY_NOUR_SFAX), (term("حي النور"), HAY_NOUR_TUNIS), (term("حي الزهور"), PLAIN_ZONE),
        (term("Sfax"), SFAX_ZONE), (term("يصفاقس"), ZoneRef(zone="يصفاقس", governorate=None, governorate_text=None)),
    ),
    procedures=((term("appel d'offres ouvert national"), "ouvert national"),),
)
AMBIG = Vocabulary(VOCAB.governorates, (*VOCAB.zones, (term("صفاقس"), SFAX_ZONE)), VOCAB.procedures)
NO_ZONES = Vocabulary(VOCAB.governorates, (), VOCAB.procedures)

FR_ACCEPT = "combien d'appels d'offres en retard à Sfax ?"
AR_ACCEPT = "كم عدد طلبات العروض المتأخرة في صفاقس ؟"
AR_ROOT = "كم عدد طلبات العروض المتأخرة"


def P(question, vocab=NO_ZONES, as_of=AS_OF):
    return parse(question, vocab, as_of)


def expect(**kw):
    base = dict(
        metrics=frozenset(), governorates=frozenset(), zone_terms=(), procedures=frozenset(), steps=frozenset(),
        periods=frozenset(), leftovers=(), leftovers_after_place_word=False, ambiguous=(), negations=(),
    )
    return Parsed(**{**base, **kw})


LATE = frozenset({"late_tenders"})


def test_french_acceptance_question_as_written():
    assert P(FR_ACCEPT) == expect(metrics=LATE, governorates=frozenset({SFAX}))


def test_arabic_acceptance_question_as_written():
    assert P(AR_ACCEPT) == expect(metrics=LATE, governorates=frozenset({SFAX}))


def test_late_payment_is_not_understood_fr():
    got = P("combien de retards de paiement à Sfax ?")
    assert got == expect(governorates=frozenset({SFAX}), leftovers=("retards", "paiement"))


def test_late_payment_is_not_understood_ar():
    got = P("كم عدد التأخيرات في الدفع في صفاقس ؟")
    assert got == expect(governorates=frozenset({SFAX}), leftovers=("التأخيرات", "الدفع"))
    assert "الدفع" in got.leftovers and not got.metrics


def test_bare_late_word_is_not_a_metric():
    assert P("combien en retard à Sfax ?") == expect(governorates=frozenset({SFAX}), leftovers=("retard",))


def test_invoices_late_is_leftover():
    got = P("combien de factures en retard à Sfax ?")
    assert got == expect(governorates=frozenset({SFAX}), leftovers=("factures", "retard"))


def test_amount_question_is_leftover():
    got = P("Quel montant total pour les appels d'offres en retard à Sfax ?")
    assert got == expect(metrics=LATE, governorates=frozenset({SFAX}), leftovers=("montant", "total"))


def test_unknown_place_french():
    got = P("combien d'appels d'offres en retard à Paris ?")
    assert got == expect(metrics=LATE, leftovers=("Paris",), leftovers_after_place_word=True)


def test_unknown_place_arabic_separate():
    got = P(AR_ROOT + " في باريس")
    assert got == expect(metrics=LATE, leftovers=("باريس",), leftovers_after_place_word=True)


def test_unknown_place_arabic_attached():
    got = P(AR_ROOT + " بباريس")
    assert got.leftovers == ("بباريس",) and got.metrics == LATE and not got.governorates
    assert got.leftovers_after_place_word is True


def test_attached_known_place():
    assert P(AR_ROOT + " بصفاقس") == expect(metrics=LATE, governorates=frozenset({SFAX}))
    assert P(AR_ROOT + " وبصفاقس") == expect(metrics=LATE, governorates=frozenset({SFAX}))


def test_beja_as_written_and_attached():
    for word in ("باجة", "بباجة", "Béja", "beja"):
        assert P(f"{AR_ROOT} {word}") == expect(metrics=LATE, governorates=frozenset({BEJA})), word


NEGATION_WORDS = [*ask_vocab.NEGATIONS_FR, *ask_vocab.NEGATIONS_AR, "ما", "n'", "excepté", "Pas"]


@pytest.mark.parametrize("word", NEGATION_WORDS)
def test_negations_are_found(word):
    for question in (f"{FR_ACCEPT.rstrip(' ?')} {word} Tunis", f"{AR_ROOT} {word} صفاقس"):
        got = P(question)
        assert got.negations, question
        assert got.metrics == frozenset() and got.governorates == frozenset()


@pytest.mark.parametrize("question", [
    "كم عدد طلبات العروض التي ما هي متأخرة في صفاقس؟",
    "كم عدد طلبات العروض المتأخرة التي ما هي في صفاقس؟",
    "appels d'offres en retard sauf à Sfax",
    "combien d'appels d'offres qui ne sont pas en retard à Sfax ?",
    "كم عدد طلبات العروض المتأخرة بدون صفاقس",
    "كم عدد طلبات العروض المتأخرة وبدون صفاقس",
    "كم عدد طلبات العروض المتأخرة بغير صفاقس",
    "كم عدد طلبات العروض المتأخرة ولا صفاقس",
])
def test_negation_sentences(question):
    assert P(question).negations


def test_negation_words_reported_as_written():
    assert P("combien d'appels d'offres en retard sauf à Sfax").negations == ("sauf",)
    assert P("combien d'appels d'offres ne sont pas en retard").negations == ("ne", "pas")


def test_ma_first_word_is_not_a_negation():
    got = P("ما هو عدد طلبات العروض المتأخرة في صفاقس")
    assert got == expect(metrics=LATE, governorates=frozenset({SFAX}))
    assert got.negations == ()


def test_negations_are_not_function_words():
    assert not ask_vocab.NEGATIONS & ask_vocab.FUNCTION_WORDS
    assert "ما" not in ask_vocab.FUNCTION_WORDS
    assert not any(n in ask_vocab.NEGATIONS for n in ("كم", "هل"))
    # a negation inside the phrase never extends it: the word is reported, nothing is answered
    assert P("appels d'offres pas en retard").negations == ("pas",)


def test_same_zone_name_two_governorates_kept_apart():
    got = P("كم عدد طلبات العروض المتأخرة في حي النور", VOCAB)
    assert got.zone_terms == ((HAY_NOUR_SFAX, HAY_NOUR_TUNIS),)
    assert got == expect(metrics=LATE, zone_terms=((HAY_NOUR_SFAX, HAY_NOUR_TUNIS),))
    assert not got.ambiguous


def test_same_zone_name_with_named_governorate_is_still_both_refs():
    got = P("كم عدد طلبات العروض المتأخرة في حي النور صفاقس", VOCAB)
    assert got.zone_terms == ((HAY_NOUR_SFAX, HAY_NOUR_TUNIS),) and got.governorates == {SFAX}


def test_single_zone_matches():
    got = P("combien d'appels d'offres en retard حي الزهور", VOCAB)
    assert got.zone_terms == ((PLAIN_ZONE,),) and got.metrics == LATE


def test_noop_phrases_are_consumed():
    assert P("combien d'appels d'offres en retard à Sfax à ce jour ?") == expect(
        metrics=LATE, governorates=frozenset({SFAX}))
    assert P("combien d'appels d'offres en retard aujourd'hui à Sfax") == expect(
        metrics=LATE, governorates=frozenset({SFAX}))
    assert P(AR_ACCEPT + " حاليا") == expect(metrics=LATE, governorates=frozenset({SFAX}))
    assert P(AR_ACCEPT + " الآن") == expect(metrics=LATE, governorates=frozenset({SFAX}))


def test_span_matching_governorate_and_zone_is_ambiguous():
    got = P("combien d'appels d'offres en retard à Sfax", VOCAB)
    assert set(got.ambiguous) == {"Sfax (gouvernorat)", "Sfax (zone)"}
    assert got.governorates == frozenset() and got.zone_terms == () and got.metrics == LATE


def test_zone_keyword_disambiguates():
    zone = P("combien d'appels d'offres en retard dans la zone Sfax", VOCAB)
    assert zone.zone_terms == ((SFAX_ZONE,),) and not zone.governorates and not zone.ambiguous
    gov = P("combien d'appels d'offres en retard dans le gouvernorat de Sfax", VOCAB)
    assert gov.governorates == {SFAX} and not gov.zone_terms and not gov.ambiguous
    gov_ar = P(AR_ROOT + " في ولاية صفاقس", AMBIG)
    assert set(P(AR_ROOT + " في صفاقس", AMBIG).ambiguous) == {"Sfax (gouvernorat)", "Sfax (zone)"}
    assert gov_ar.governorates == {SFAX} and not gov_ar.zone_terms and not gov_ar.ambiguous
    zone_ar = P(AR_ROOT + " في منطقة صفاقس", AMBIG)
    assert zone_ar.zone_terms == ((SFAX_ZONE,),) and not zone_ar.governorates


def test_two_metric_phrases_are_both_returned():
    got = P("combien d'appels d'offres en retard et d'appels d'offres en cours à Sfax")
    assert got == expect(metrics=frozenset({"late_tenders", "open_tenders"}), governorates=frozenset({SFAX}))


def test_two_governorates_are_both_returned():
    got = P("combien d'appels d'offres en retard à Sfax et à Tunis")
    assert got == expect(metrics=LATE, governorates=frozenset({SFAX, TUNIS}))


def test_tender_noun_with_step_is_open_tenders():
    got = P("combien d'appels d'offres en cours d'évaluation à Sfax ?")
    assert got == expect(
        metrics=frozenset({"open_tenders"}), governorates=frozenset({SFAX}), steps=frozenset({"under_evaluation"}))
    noun_step = P("combien d'appels d'offres à la commission à Sfax ?")
    assert noun_step == expect(
        metrics=frozenset({"open_tenders"}), governorates=frozenset({SFAX}), steps=frozenset({"at_commission"}))
    ar = P("كم عدد طلبات العروض لدى لجنة في صفاقس")
    assert ar.metrics == {"open_tenders"} and ar.steps == {"at_commission"} and not ar.leftovers


def test_tender_noun_alone_is_leftover():
    got = P("combien d'appels d'offres à Sfax ?")
    assert got == expect(governorates=frozenset({SFAX}), leftovers=("appels", "offres"))


def test_noun_with_step_but_other_metric_keeps_noun_as_leftover():
    got = P("duree moyenne d'evaluation des marchés à la commission")
    assert got.metrics == {"avg_evaluation_days"} and got.leftovers == ("marchés",)


def test_period_month_and_year():
    q = "combien d'appels d'offres en retard à Sfax"
    assert P(q + " en janvier").periods == {("2026-01", "2026-01")}
    assert P(q + " en janvier 2025").periods == {("2025-01", "2025-01")}
    assert P(q + " en 2026").periods == {("2026-01", "2026-12")}
    assert P(q + " cette année").periods == {("2026-01", "2026-12")}
    assert P(q + " ce mois").periods == {("2026-11", "2026-11")}
    assert P(AR_ACCEPT + " في جانفي").periods == {("2026-01", "2026-01")}
    assert P(AR_ACCEPT + " في ديسمبر 2025").periods == {("2025-12", "2025-12")}
    assert P(AR_ACCEPT + " هذه السنة").periods == {("2026-01", "2026-12")}
    assert P(AR_ACCEPT + " هذا الشهر").periods == {("2026-11", "2026-11")}
    full = P(q + " en février 2026")
    assert full == expect(metrics=LATE, governorates=frozenset({SFAX}), periods=frozenset({("2026-02", "2026-02")}))


def test_other_metric_phrases_and_filters():
    assert P("lots proches de J120 à Sfax") == expect(
        metrics=frozenset({"near_j120_lots"}), governorates=frozenset({SFAX}))
    assert P("lots proches de J-120") .metrics == {"near_j120_lots"}
    assert P("quelle est la durée moyenne de l'évaluation à Sfax").metrics == {"avg_evaluation_days"}
    assert P("date de fin probable à Sfax").metrics == {"completion_forecast"}
    assert P("متوسط مدة التقييم في صفاقس") == expect(
        metrics=frozenset({"avg_evaluation_days"}), governorates=frozenset({SFAX}))
    got = P("combien d'appels d'offres en attente de signature à Sfax")
    assert got.steps == {"approved_waiting_signature"} and got.metrics == {"open_tenders"}
    proc = P("combien d'appels d'offres en retard appel d'offres ouvert national", VOCAB)
    assert proc.procedures == {"ouvert national"} and proc.metrics == LATE


def test_function_words_are_not_consumed_as_first_word_of_a_phrase():
    got = P("en retard à Sfax")
    assert got.leftovers == ("retard",) and not got.metrics


def test_ar_prefix_quirk_never_matches_a_vocabulary_entry():
    # فيصفاقس yields the form يصفاقس (only ف stripped); a vocabulary entry with that spelling must not match.
    assert "يصفاقس" in tokens("فيصفاقس")[0].variants
    got = P(AR_ROOT + " فيصفاقس", VOCAB)
    assert got.governorates == {SFAX} and got.zone_terms == () and not got.ambiguous and not got.leftovers
    # without Sfax in the vocabulary, the quirk form must not make a zone match: the token is a leftover
    only_zone = Vocabulary((), VOCAB.zones, ())
    gone = P(AR_ROOT + " فيصفاقس", only_zone)
    assert gone.zone_terms == () and gone.leftovers == ("فيصفاقس",)
    # the entry still matches when it is written as such
    assert P(AR_ROOT + " يصفاقس", only_zone).zone_terms == ((ZoneRef(zone="يصفاقس", governorate=None, governorate_text=None),),)


def test_unknown_word_after_known_place_is_not_place_flagged():
    got = P("combien d'appels d'offres en retard à Sfax pour Paris")
    assert got.leftovers == ("Paris",) and got.leftovers_after_place_word is False
