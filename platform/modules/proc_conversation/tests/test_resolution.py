"""The merge rules R1 to R10, each with its test, then the dialogues built on read_cues + resolve."""
import logging

import pytest

from modules.proc_conversation.contract import ConversationState, Cues, Named, read_cues, resolve


def S(**kwargs) -> ConversationState:
    return ConversationState(**kwargs)


def run(state: ConversationState, question: str, **named):
    """read_cues on the question, `named` built from its cued references plus explicit overrides."""
    cues = read_cues(question)
    base = {"tenders": cues.tenders, "lot": cues.lot, "days": cues.days, "article_count": len(cues.articles),
            "article": cues.articles[0] if len(cues.articles) == 1 else None, "language": cues.language}
    base.update(named)
    return resolve(state, cues, Named(**base))


def test_r1_explicit_beats_stored():
    res = run(S(tender=12, lot=1, article="5", evaluation_max_days=30, nature="works"), "Non, marché 15, article 7",)
    assert res.references.tender == 15 and res.references.article == "7"
    assert res.references.lot is None
    assert "tender" not in res.inherited and "article" not in res.inherited


def test_r1_screen_named_beats_stored_without_cue():
    res = resolve(S(tender=12), Cues(), Named(tenders=(20,), lot=3))
    assert res.references.tender == 20 and res.references.lot == 3


def test_r2_anaphora_binds_stored_tender_and_lot():
    res = run(S(tender=12, lot=2), "Et ce marché ?")
    assert (res.references.tender, res.references.lot) == (12, 2)
    assert res.inherited >= {"tender", "lot"}


def test_r2_tender_anaphora_alone_inherits_only_tender_and_lot():
    res = run(S(tender=12, lot=2, article="5", evaluation_max_days=30, topic="what_if"), "Quel est l'état de ce marché ?")
    assert res.references.tender == 12 and res.references.article is None
    assert res.references.evaluation_max_days is None and not res.reuse_route


def test_r2_article_anaphora_binds_stored_article():
    res = run(S(tender=12, article="50"), "Que dit cet article ?")
    assert res.references.article == "50" and res.references.tender is None
    assert "article" in res.inherited


def test_r2_correction_and_continuation_bind_without_anaphora():
    assert run(S(tender=12), "Non, pour 20 jours").references.tender == 12
    assert run(S(tender=12), "Et pour 20 jours ?").references.tender == 12
    assert run(S(article="50"), "Et en arabe ?").references.article == "50"


def test_r3_tender_anaphora_with_nothing_to_bind_asks():
    res = run(S(), "Et ce même marché ?")
    assert res.missing_tender and res.references.tender is None
    assert not run(S(tender=12), "Et ce même marché ?").missing_tender
    assert not run(S(), "ce marché, marché 15").missing_tender


def test_r4_correction_keeps_the_rest():
    state = S(tender=12, lot=2, article="50", evaluation_max_days=30, nature="works", category="works",
              topic="what_if", sections=("tender", "procedure"))
    res = run(state, "Non, plutôt des fournitures", nature="supplies", category="other_supplies_and_services")
    assert res.references.tender == 12 and res.references.lot == 2 and res.references.article == "50"
    assert res.references.evaluation_max_days == 30
    assert (res.references.nature, res.references.category) == ("supplies", "other_supplies_and_services")
    assert res.reuse_route


def test_r4_correction_inherits_nature_with_category():
    res = run(S(nature="works", category="works"), "Non")
    assert (res.references.nature, res.references.category) == ("works", "works")


def test_r4_continuation_inherits_references_not_route():
    res = run(S(tender=12, evaluation_max_days=30, topic="what_if", sections=("tender",)), "Et ensuite ?")
    assert res.references.tender == 12 and res.references.evaluation_max_days == 30
    assert not res.reuse_route


def test_r4_reuse_route_needs_something_stored():
    assert not run(S(tender=12), "Non").reuse_route
    assert run(S(sections=("article",)), "Non").reuse_route
    assert run(S(topic="alerts"), "Non").reuse_route


def test_r5_fresh_question_inherits_nothing_but_language():
    state = S(tender=12, lot=2, article="50", evaluation_max_days=30, nature="works", category="works",
              topic="what_if", sections=("tender",), language="ar")
    res = run(state, "Quel est le risque ?")
    assert res.references == S(language="ar")
    assert res.inherited == {"language"} and not res.reuse_route


def test_fresh_question_inherits_nothing_but_language_with_bare_cue_free_numbers():
    res = run(S(tender=12, language="aeb"), "marché 15")
    assert res.references == S(tender=15, language="aeb")


def test_r6_language_named_beats_stored():
    assert run(S(language="ar"), "en français").references.language == "fr"
    assert run(S(language="ar"), "Quel risque ?").references.language == "ar"
    assert run(S(), "Quel risque ?").references.language is None


def test_r7_bare_number_in_assisted_turn_is_unclear():
    for question in ("Non, le 15", "Non, 5000", "Et 15 ?", "Et pour ce marché, 2026 ?"):
        res = run(S(tender=12, evaluation_max_days=30), question)
        assert res.unclear_number, question
        assert res.references.tender is None and res.references.evaluation_max_days is None
        assert res.inherited <= {"language"} and not res.reuse_route


def test_r7_fresh_bare_number_is_not_unclear():
    assert not run(S(tender=12), "Quel risque en 2026 ?").unclear_number


def test_r7_article_number_is_never_unclear():
    res = run(S(tender=12), "Et pour ce même marché, que dit l'article 50 ?")
    assert not res.unclear_number
    assert (res.references.tender, res.references.article) == (12, "50")
    assert not run(S(), "que dit l'article 50 ?").unclear_number


def test_r8_two_named_tenders_are_never_overwritten():
    res = run(S(tender=20, lot=1), "Non, marché 12 et marché 15")
    assert res.references.tender is None and res.references.lot is None
    assert not res.missing_tender and "tender" not in res.inherited


def test_two_named_tenders_inherit_nothing():
    res = resolve(S(tender=20, lot=1, article="5"), Cues(correction=True), Named(tenders=(12, 15), lot=2))
    assert res.references.tender is None and res.references.lot is None
    assert res.references.article == "5"


def test_r9_lot_alone_takes_stored_tender():
    res = run(S(tender=12, lot=1), "Et pour le lot 2 ?")
    assert (res.references.tender, res.references.lot) == (12, 2)
    assert "tender" in res.inherited and "lot" not in res.inherited


def test_lot_only_takes_stored_tender():
    res = resolve(S(tender=12, lot=1), Cues(continuation=True, lot_only=True, lot=3), Named(lot=3))
    assert (res.references.tender, res.references.lot) == (12, 3)


def test_r9_lot_alone_without_stored_tender_stays_lot_only():
    res = run(S(), "Et pour le lot 2 ?")
    assert res.references.tender is None and res.references.lot is None and res.valid


def test_r9_named_tender_without_lot_clears_stored_lot():
    res = run(S(tender=12, lot=2), "Non, marché 15")
    assert (res.references.tender, res.references.lot) == (15, None)


def test_r9_category_never_without_nature():
    res = resolve(S(), Cues(), Named(category="works"))
    assert res.valid and res.references.category is None and res.references.nature is None


def test_r10_invalid_after_merge_writes_nothing(caplog):
    with caplog.at_level(logging.WARNING):
        res = resolve(S(tender=12), Cues(), Named(tenders=(10000,), lot=100))
    assert not res.valid and res.references is None
    assert res.inherited == frozenset()
    records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(records) == 1
    text = records[0].getMessage()
    assert "tender" in text and "10000" not in text and "100" not in text.replace("tender", "")


def test_out_of_bounds_named_is_invalid():
    assert not resolve(S(), Cues(), Named(tenders=(10000,))).valid
    assert not resolve(S(), Cues(), Named(tenders=(0,))).valid
    assert not resolve(S(), Cues(), Named(tenders=(5,), lot=100)).valid
    assert not resolve(S(), Cues(), Named(days=(3651,))).valid
    assert not resolve(S(), Cues(), Named(article="not a key")).valid
    assert resolve(S(), Cues(), Named(tenders=(9999,), lot=99, days=(3650,))).valid


def test_correction_of_duration():
    res = run(S(tender=12, evaluation_max_days=30, topic="what_if"), "Non, plutôt 20 jours")
    assert res.references.evaluation_max_days == 20 and res.references.tender == 12 and res.reuse_route


def test_two_named_durations_inherit_nothing():
    res = run(S(evaluation_max_days=30), "Non, 20 jours ou 40 jours")
    assert res.references.evaluation_max_days is None


def test_bare_correction_is_unclear():
    for question in ("Non, le 15", "Non, 5000"):
        res = run(S(tender=12), question)
        assert res.unclear_number and res.references.tender is None


def test_amount_correction_keeps_tender():
    res = run(S(tender=12), "Non, 5000 DT.")
    assert not res.unclear_number
    assert res.references == S(tender=12)
    assert "5000" not in res.model_dump_json()


def test_amount_forms_never_enter_the_references():
    for question in ("Non, le marché 5000 DT.", "marché 5000 dinars", "الصفقة 5000 دينار", "el safka 5000 dt"):
        res = run(S(tender=12), question)
        assert res.references.tender in (12, None), question
        assert "5000" not in res.model_dump_json(), question


def test_issue_dialogue_fr():
    state = S()
    res = run(state, "Quel est l'état du marché 12 ?")
    state = res.references
    assert state.tender == 12
    res = run(state, "Et pour ce même marché, que dit l'article 50 ?")
    assert (res.references.tender, res.references.article) == (12, "50") and not res.unclear_number
    state = res.references
    res = run(state, "Non, marché 15")
    assert res.references.tender == 15 and res.references.article == "50"
    res = run(res.references, "Et pour le lot 2 ?")
    assert (res.references.tender, res.references.lot, res.references.article) == (15, 2, "50")


def test_issue_dialogue_ar():
    res = run(S(), "ما حالة الصفقة 12؟")
    assert res.references.tender == 12
    res = run(res.references, "وبالنسبة لنفس الصفقة، ماذا يقول الفصل 50؟")
    assert (res.references.tender, res.references.article) == (12, "50")
    res = run(res.references, "لا، الصفقة 15")
    assert (res.references.tender, res.references.article) == (15, "50")
    res = run(res.references, "بالعربية")
    assert res.references.language == "ar"


def test_arabizi_dialogue_with_in_word_digits():
    res = run(S(tender=12), "la, 9asdi el safka 15")
    assert res.references.tender == 15 and not res.unclear_number


@pytest.mark.parametrize("cues", [Cues(), Cues(correction=True), Cues(tender_anaphora=True, has_bare=True)])
def test_empty_state_and_empty_named_resolve_to_empty_references(cues):
    res = resolve(S(), cues, Named())
    assert res.valid and res.references == S()
