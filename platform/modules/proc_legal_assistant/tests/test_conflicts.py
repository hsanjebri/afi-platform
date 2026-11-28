from datetime import date, datetime
from dataclasses import replace

from kernel.results import RuleResult
from modules.proc_legal_assistant.facts import caption, cite, nature_facts, tender_facts
from modules.proc_legal_assistant.models import ConflictFlag
from modules.proc_legal_assistant.nature import NatureResult
from modules.proc_legal_assistant.targets import Target
from modules.proc_contracts.contract import TenderLot
from modules.proc_legal import contract as legal
from modules.proc_legal_assistant.tests.test_facts import AS_OF, Recorder, lookup, state


def validity(day, citable):
    return RuleResult(rule_id="offer_validity_legal_120", value=day, formula="f", source="s", kind="legal",
                      status="active" if citable else "to_confirm",
                      details={"citable": citable, "article": "56", "version": "v1"})


def tender_conflicts(result, opening=datetime(2026, 3, 2)):
    rec = Recorder(legal_offer_validity=lambda o: result)
    one_lot = TenderLot(id="12.1", n=12, lot_index=1, status="published", kind="works", opening=opening)
    target = Target(tender=12, lot=one_lot, lots=[one_lot])
    return tender_facts(target, can_read_risk=False, lang="fr", as_of=AS_OF, ports=rec.ports).conflicts


def test_citation_missing_names_both_sources():
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {}  # the text holds no such article
    rec.ports = replace(rec.ports, list_texts=lambda: [legal.LegalText(
        text_id="fictif-decret", rank="decree", versions=[legal.LegalVersion(
            version="v1", effective_date=date(2020, 1, 1), label="legal", fictitious=False,
            languages={"fr": legal.VersionLanguage(title="t", articles=1, indexed=True)})])])
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports)
    assert facts.conflicts == [ConflictFlag(
        kind="citation_missing", subject="article_50_thresholds",
        source_a="article_50_thresholds: article 50", source_b="fictif-decret: version v1")]


def test_no_citation_conflict_when_the_article_exists():
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {("fictif-decret", "50"): lookup()}
    assert cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports).conflicts == []


def test_offer_validity_only_when_citable_and_different():
    different = tender_conflicts(validity(date(2026, 7, 15), True))
    assert different == [ConflictFlag(kind="offer_validity", subject="offer_validity",
                                      source_a="J120 (AFI): 2026-07-01", source_b="legal: 2026-07-15")]
    assert tender_conflicts(validity(date(2026, 7, 1), True)) == []   # same as J120
    assert tender_conflicts(validity(date(2026, 7, 15), False)) == []  # not citable: no legal date at all


def test_nature_conflict_names_both_sources():
    disagree = NatureResult(nature="works", category="works", source="tender", question_nature="supplies",
                            tender_nature="works")
    facts = nature_facts(disagree, lang="fr")
    assert facts.conflicts == [ConflictFlag(kind="nature", subject="nature", source_a="tracking sheet: works",
                                            source_b="question: supplies")]
    assert facts.remarks == ["La nature vient de la classification du fichier de suivi : à confirmer."]
    agree = NatureResult(nature="works", category="works", source="tender", question_nature="works",
                         tender_nature="works")
    assert nature_facts(agree, lang="fr").conflicts == []
    assert nature_facts(NatureResult(nature="works", source="question", question_nature="works"),
                        lang="fr").remarks == []


def test_captions_in_both_languages():
    for kind in ("citation_missing", "offer_validity", "nature"):
        flag = ConflictFlag(kind=kind, subject="article_50_thresholds", source_a="a", source_b="b")
        fr, ar = caption(flag, "fr"), caption(flag, "ar")
        assert fr and any("؀" <= c <= "ۿ" for c in ar) and not any("؀" <= c <= "ۿ" for c in fr)
    flag = ConflictFlag(kind="citation_missing", subject="rule_x", source_a="a", source_b="b")
    assert "rule_x" in caption(flag, "fr") and "rule_x" in caption(flag, "ar")
