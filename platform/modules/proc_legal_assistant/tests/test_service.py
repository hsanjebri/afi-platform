from datetime import date

from kernel.results import RuleResult
from modules.proc_legal_assistant import service
from modules.proc_legal_assistant.notes import BY_ID, NONE_ROUTE
from modules.proc_legal_assistant.service import ask
from modules.proc_legal import contract as legal
from modules.proc_legal_assistant.tests.legal_helpers import (  # noqa: F401  (re-exported for the other test files)
    AS_OF, FR_TEXT, ForbiddenRunner, Risk, Runner, go, lot, make_ports, reply, request,
)


def test_nature_unknown_asks_without_model_call():
    answer = go("Quelle procédure pour 350 000 DT TTC ?", runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "nature_unknown"
    assert answer.prompt and not answer.sentences and not answer.notes


def test_category_unknown_asks():
    answer = go("Quelle procédure pour des fournitures à 350 000 DT ?", runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "category_unknown"


def test_amount_ambiguous_asks():
    answer = go("Travaux à 350.000 DT, quelle procédure ?", runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "amount_ambiguous"
    too_precise = go("Travaux à 350000,0001 DT", runner=ForbiddenRunner())
    assert too_precise.reason == "amount_too_precise"


def test_target_unknown_asks():
    answer = go("Où en est le marché 99 ?", runner=ForbiddenRunner())
    assert answer.outcome == "needs_input" and answer.reason == "target_unknown"
    assert "99" in answer.prompt
    ambiguous = go("Comparer marché 12 et marché 13", runner=ForbiddenRunner())
    assert ambiguous.reason == "target_ambiguous"
    assert go("lot 2 ?", runner=ForbiddenRunner()).reason == "target_incomplete"


def test_search_when_nothing_else():
    ports, calls = make_ports()
    answer = go("Que dit la loi sur les offres anormalement basses ?", ports=ports)
    assert answer.outcome == "answered" and answer.sections == ["search"]
    assert calls["search"][0][1]["level"] == "confidential"
    assert [s.kind for s in answer.sentences] == ["search_empty"]


def test_sections_combine():
    answer = go("Marché 12 : travaux à 350 000 DT TTC, quelle procédure ?", can_read_risk=True)
    assert answer.sections == ["tender", "procedure"]
    kinds = {s.kind for s in answer.sentences}
    assert {"tender_status", "tender_j120", "procedure", "committee", "tender_risk"} <= kinds


def test_notes_appended_from_catalogue():
    runner = Runner(reply("estimate_basis", text="Optez pour le négocié"), reply(NONE_ROUTE))
    answer = go("Travaux à 350 000 DT TTC, quelle procédure ?", runner=runner)
    assert answer.notes_status == "selected"
    assert [n.id for n in answer.notes] == ["estimate_basis"]
    assert answer.notes[0].text == BY_ID["estimate_basis"].text["fr"]
    assert "négocié" not in answer.model_dump_json()
    assert all(call[1].level == "confidential" for call in runner.calls)


def test_notes_unavailable_remark():
    answer = go("Travaux à 350 000 DT TTC", runner=Runner(RuntimeError("down")))
    assert answer.notes_status == "unavailable" and answer.notes == []
    assert answer.sentences
    assert any("indisponibles" in r for r in answer.remarks)
    arabic = go("Travaux à 350 000 DT TTC", runner=Runner(RuntimeError("down")), language="ar")
    assert any("غير متاحة" in r for r in arabic.remarks)


def test_fictitious_corpus_flag():
    article = legal.ArticleLookup(
        text_id="fictif-decret", article="50", version="v2", effective_date=date(2020, 1, 1), rank="decree",
        label="legal", fictitious=True,
        fr=legal.ArticleText(language="fr", title="Décret fictif", heading="Article", text=FR_TEXT), ar=None)
    texts = [legal.LegalText(text_id="fictif-decret", rank="decree", versions=[
        legal.LegalVersion(version="v2", effective_date=date(2020, 1, 1), label="legal", fictitious=True,
                           languages={})])]
    ports, _ = make_ports(list_texts=lambda: texts, get_article=lambda *a, **k: article)
    answer = go("Que dit l'article 50 ?", ports=ports)
    assert answer.sections == ["article"] and answer.fictitious_corpus is True
    assert answer.citations and answer.citations[0].fictitious


def test_humans_decide_remark():
    for lang, marker in (("fr", "ne décide"), ("ar", "لا يقرر")):
        answer = go("Que dit la loi ?", language=lang)
        assert marker in answer.remarks[-1]
        assert answer.level == "confidential"


def test_risk_flag_passed_to_tender_facts():
    ports, calls = make_ports()
    without = go("Où en est le marché 12 ?", ports=ports, can_read_risk=False)
    assert calls["risk"] == [] and "tender_risk" not in {s.kind for s in without.sentences}
    with_risk = go("Où en est le marché 12 ?", ports=ports, can_read_risk=True)
    assert calls["risk"] == [12] and "tender_risk" in {s.kind for s in with_risk.sentences}


def test_screen_target_and_tender_nature_need_no_question_nature():
    answer = go("Quelle procédure pour 350 000 DT TTC ?", tender=12)
    assert answer.outcome == "answered" and "procedure" in answer.sections
    assert any("fichier de suivi" in r for r in answer.remarks)


def test_defaults_are_looked_up_at_call_time(monkeypatch):
    ports, _ = make_ports()
    monkeypatch.setattr(service, "default_ports", lambda: ports)
    runner = Runner(reply(NONE_ROUTE))
    monkeypatch.setattr(service, "DEFAULT_RUNNER", runner)
    answer = ask(request("Travaux à 350 000 DT TTC"), can_read_risk=False, as_of=AS_OF)
    assert answer.outcome == "answered" and len(runner.calls) == 1


def test_today_is_a_date():
    assert isinstance(service._today(), date)


def test_conflict_carries_a_caption_in_the_request_language_naming_both_sources():
    different = RuleResult(rule_id="offer_validity_legal_120", value=date(2026, 7, 15), formula="f", source="s",
                           kind="legal", status="active", details={"citable": True, "article": "56", "version": "v1"})
    ports, _ = make_ports(legal_offer_validity=lambda o: different)
    fr = go("Où en est le marché 12 ?", ports=ports, language="fr")
    ar = go("Où en est le marché 12 ?", ports=ports, language="ar")
    [conflict] = fr.conflicts
    assert conflict.kind == "offer_validity" and conflict.source_a and conflict.source_b  # raw fields kept
    assert "validité légale" in conflict.caption and "J120" in conflict.caption
    [conflict_ar] = ar.conflicts
    assert any("؀" <= c <= "ۿ" for c in conflict_ar.caption) and "120" in conflict_ar.caption
    assert not any("؀" <= c <= "ۿ" for c in conflict.caption)


JURY_FR = "L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché."
JURY_AR = "تريد الوكالة شراء 50 حاسوبا. ساعدني على إعداد هذه الصفقة."


def test_jury_sentence_needs_no_amount_and_suggests_preparation():
    from modules.proc_legal_assistant.parsing import parse
    for question, lang in ((JURY_FR, "fr"), (JURY_AR, "ar")):
        assert parse(question, make_ports()[0].normalize_article_key).amount is None  # 50 is a quantity
        answer = go(question, runner=ForbiddenRunner(), language=lang)
        assert answer.outcome == "needs_input" and answer.reason == "amount_missing"
        assert answer.suggest == "preparation" and answer.prompt and not answer.sentences


def test_preparation_without_nature_asks_the_nature():
    answer = go("Aide-moi à préparer ce marché", runner=ForbiddenRunner())
    assert (answer.outcome, answer.reason, answer.suggest) == ("needs_input", "nature_unknown", "preparation")


def test_preparation_with_an_amount_still_answers_and_suggests():
    answer = go("Aide-moi à préparer ce marché de fournitures informatiques de 150 000 DT")
    assert answer.outcome == "answered" and "procedure" in answer.sections and answer.suggest == "preparation"


def test_amount_question_has_no_suggest():
    answer = go("Quelle procédure pour des fournitures informatiques de 150 000 DT ?")
    assert answer.outcome == "answered" and answer.suggest is None
    assert go("Quelle procédure pour 350 000 DT TTC ?", runner=ForbiddenRunner()).suggest is None
