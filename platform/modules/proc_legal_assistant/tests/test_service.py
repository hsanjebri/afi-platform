from dataclasses import replace
from datetime import date, datetime

import pytest

from kernel.results import RuleResult
from modules.agent.contract import AgentReply
from modules.proc_legal_assistant import service
from modules.proc_legal_assistant.models import AskRequest
from modules.proc_legal_assistant.notes import BY_ID, NONE_ROUTE
from modules.proc_legal_assistant.ports import default_ports
from modules.proc_legal_assistant.service import ask
from modules.proc_contracts.contract import TenderLot
from modules.proc_legal import contract as legal

AS_OF = date(2026, 6, 1)
FR_TEXT = "Phrase inventée pour un test."


class Runner:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, spec, request):
        self.calls.append((spec, request))
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ForbiddenRunner:
    def __call__(self, spec, request):
        raise AssertionError("the model must not be called")


def reply(route=None, outcome="out_of_scope", text="x"):
    return AgentReply(text=text, outcome=outcome, route=route)


def lot(**fields):
    base = dict(id="12.1", n=12, lot_index=1, status="published", kind="works", opening=datetime(2026, 3, 2))
    return TenderLot(**{**base, **fields})


class Risk:
    risk_display = "12 % (simulé)"


def make_ports(**overrides):
    calls = {"risk": [], "search": []}

    def tender_risk(n):
        calls["risk"].append(n)
        return Risk()

    def search(question, **kwargs):
        calls["search"].append((question, kwargs))
        return []

    base = replace(default_ports(), list_texts=lambda: [], get_article=lambda *a, **k: None,
                   get_tender=lambda n: [lot()] if n == 12 else [], tender_risk=tender_risk, search=search)
    return replace(base, **overrides), calls


def request(question, **fields):
    return AskRequest(question=question, **fields)


def go(question, runner=None, can_read_risk=False, ports=None, **fields):
    ports = ports or make_ports()[0]
    return ask(request(question, **fields), can_read_risk=can_read_risk, as_of=AS_OF, ports=ports,
               runner=runner or Runner(reply(NONE_ROUTE)))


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
