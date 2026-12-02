import ast
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from kernel.results import RuleResult
from modules.proc_legal_assistant import facts as facts_module
from modules.proc_legal_assistant.facts import (
    COMMITTEE_STAGE, LABEL_OF_KIND, article_facts, cite, procedure_facts, search_facts, status_clause, tender_facts,
)
from modules.proc_legal_assistant.models import SentenceKind
from modules.proc_legal_assistant.nature import NatureResult
from modules.proc_legal_assistant.ports import default_ports
from modules.proc_legal_assistant.targets import Target
from modules.proc_contracts.contract import TenderLot
from modules.proc_legal import contract as legal
from modules.proc_rules.contract import CitationState

AS_OF = date(2026, 6, 1)
FR_TEXT = "Phrase inventée pour un test."


def state(rule_id="article_50_thresholds", status="to_confirm", article="50", version=None, missing=(),
          text="decree"):
    return CitationState(rule_id=rule_id, kind="legal", catalogue_status=status, status=status, text=text,
                         article=article, fingerprint="f", version=version, missing=list(missing))


def lookup(article="50", version="v1", fr=FR_TEXT, ar=None, fictitious=False, text_id="fictif-decret"):
    return legal.ArticleLookup(
        text_id=text_id, article=article, version=version, effective_date=date(2020, 1, 1), rank="decree",
        label="legal", fictitious=fictitious,
        fr=legal.ArticleText(language="fr", title="Décret fictif", heading="Article", text=fr) if fr else None,
        ar=legal.ArticleText(language="ar", title="مرسوم وهمي", heading="الفصل", text=ar) if ar else None)


def corpus(*texts):
    def make(text_id, rank="decree", versions=(("v1", date(2020, 1, 1)),)):
        return legal.LegalText(text_id=text_id, rank=rank, versions=[
            legal.LegalVersion(version=v, effective_date=d, label="legal", fictitious=False,
                               languages={"fr": legal.VersionLanguage(title="t", articles=1, indexed=True)})
            for v, d in versions])
    return [make(*t) if isinstance(t, tuple) else make(t) for t in texts]


class Recorder:
    """Real proc_rules functions over the shipped catalogue, with recorded citation lookups."""

    def __init__(self, **overrides):
        self.citation_calls: list[str] = []
        self.procedure_args: list[tuple] = []
        self.case_args: list[tuple] = []
        self.search_calls: list[dict] = []
        self.article_calls: list[tuple] = []
        base = default_ports()
        self.states = overrides.pop("states", {})
        self.articles = overrides.pop("articles", {})
        self.ports = replace(
            base, citation_state=self.citation_state, select_procedure=self.select_procedure,
            committee_case=self.committee_case, get_article=self.get_article,
            **{"list_texts": lambda: [], **overrides})

    def citation_state(self, rule_id):
        self.citation_calls.append(rule_id)
        return self.states[rule_id] if rule_id in self.states else default_ports().citation_state(rule_id)

    def select_procedure(self, category, amount):
        self.procedure_args.append((category, amount))
        return default_ports().select_procedure(category, amount)

    def committee_case(self, stage, category, estimated_ttc):
        self.case_args.append((stage, category, estimated_ttc))
        return default_ports().committee_case(stage, category, estimated_ttc)

    def get_article(self, text_id, article, version=None, at=None):
        self.article_calls.append((text_id, article, version, at))
        return self.articles.get((text_id, article)) if self.articles else None


def works():
    return NatureResult(nature="works", category="works", source="question", question_nature="works")


def procedure(amount, nature=None, lang="fr", rec=None):
    rec = rec or Recorder()
    return procedure_facts(Decimal(amount), nature or works(), lang=lang, as_of=AS_OF, ports=rec.ports), rec


def kinds(facts):
    return [s.kind for s in facts.sentences]


def one(facts, kind):
    found = [s for s in facts.sentences if s.kind == kind]
    assert len(found) == 1, kind
    return found[0]


def lot(**fields):
    base = dict(id="12.1", n=12, lot_index=1, status="published", kind="works", opening=datetime(2026, 3, 2))
    return TenderLot(**{**base, **fields})


def target(**fields):
    one_lot = lot(**fields)
    return Target(tender=one_lot.n, lot=one_lot, lots=[one_lot])


def tender(rec=None, can_read_risk=False, **fields):
    rec = rec or Recorder()
    return tender_facts(target(**fields), can_read_risk=can_read_risk, lang="fr", as_of=AS_OF, ports=rec.ports), rec


class Risk:
    risk_display = "12 % (simulé)"


class ObservedRisk:
    risk_display = "100 % (constaté)"


# ---- procedure ----
def test_works_inside_range_gives_simplified_and_invitation():
    facts, _ = procedure("350000")
    assert "procédure simplifiée" in one(facts, "procedure").text
    assert "3 jours ouvrables" in one(facts, "invitation").text
    assert "350\u202f000" in one(facts, "amount").text
    assert facts.boundary is False


@pytest.mark.parametrize("amount", ["200000", "500000"])
def test_works_on_each_bound_asks_a_person(amount):
    facts, _ = procedure(amount)
    sentence = one(facts, "procedure")
    assert "montant sur une borne" in sentence.text and "boundary" in sentence.flags
    assert "invitation" not in kinds(facts) and facts.boundary is True


@pytest.mark.parametrize("amount,expected", [
    ("199999.999", "non fixée"), ("200000.001", "simplifiée"), ("499999.999", "simplifiée"),
    ("500000.001", "non fixée"), ("0", "non fixée")])
def test_amount_beside_threshold_outcome(amount, expected):
    facts, rec = procedure(amount)
    assert expected in one(facts, "procedure").text
    assert "appel d'offres" not in " ".join(s.text for s in facts.sentences).lower()
    assert rec.procedure_args == [("works", Decimal(amount))]
    assert rec.case_args == [(COMMITTEE_STAGE, "works", Decimal(amount))]
    assert all(type(v) is Decimal for v in (rec.procedure_args[0][1], rec.case_args[0][2]))


@pytest.mark.parametrize("category,low,high", [
    ("works", "200000", "500000"), ("it_telecom_studies_and_supplies", "100000", "200000"),
    ("other_supplies_and_services", "100000", "300000"), ("other_studies", "50000", "100000")])
def test_each_category_reads_its_own_bounds(category, low, high):
    nature = NatureResult(nature="works", category=category)
    inside, _ = procedure(str(Decimal(low) + 1), nature)
    on_low, _ = procedure(low, nature)
    on_high, _ = procedure(high, nature)
    below, _ = procedure(str(Decimal(low) - 1), nature)
    assert "simplifiée" in one(inside, "procedure").text
    assert on_low.boundary and on_high.boundary
    assert "non fixée" in one(below, "procedure").text


def test_procedure_needs_a_category():
    with pytest.raises(ValueError):
        procedure_facts(Decimal("1"), NatureResult(), lang="fr", as_of=AS_OF, ports=Recorder().ports)


def test_arabic_sentences_use_arabic_templates():
    facts, _ = procedure("350000", lang="ar")
    assert "المسطرة المبسطة" in one(facts, "procedure").text
    assert "المبلغ" in one(facts, "amount").text


# ---- labels ----
def test_each_sentence_kind_has_its_label():
    rec = Recorder(tender_risk=lambda n: Risk(), search=lambda *a, **k: [hit()], get_tender=lambda n: [])
    rec.articles = {("fictif-decret", "50"): lookup()}
    rec.ports = replace(rec.ports, corpus_text_id=lambda key: "fictif-decret")
    emitted = procedure_facts(Decimal("350000"), works(), lang="fr", as_of=AS_OF, ports=rec.ports)
    emitted.extend(article_facts("50", lang="fr", as_of=AS_OF, ports=rec.ports))
    emitted.extend(article_facts("999", lang="fr", as_of=AS_OF, ports=rec.ports))
    emitted.extend(search_facts("q", lang="fr", ports=rec.ports))
    emitted.extend(tender_facts(target(), can_read_risk=True, lang="fr", as_of=AS_OF, ports=rec.ports))
    emitted.extend(search_facts("q", lang="fr", ports=replace(rec.ports, search=lambda *a, **k: [])))
    emitted.extend(search_facts("q", lang="fr", ports=replace(rec.ports, search=_unavailable)))
    assert {s.kind for s in emitted.sentences} == set(SentenceKind.__args__) == set(LABEL_OF_KIND)
    for s in emitted.sentences:
        if s.kind == "search_hit":
            assert s.label == "recommendation"
        elif s.kind == "article" and "introuvable" in s.text:
            assert s.label == "internal"
        else:
            assert s.label == LABEL_OF_KIND[s.kind], s.kind


def hit(label="recommendation", fictitious=False, language="fr"):
    return legal.LegalHit(text_id="fictif-guide", article="2", version="v1", language=language, label=label,
                          rank="guide", effective_date=date(2020, 1, 1), fictitious=fictitious, heading="Titre",
                          excerpt=FR_TEXT, score=0.5)


def _unavailable(*args, **kwargs):
    raise legal.SearchUnavailable("TimeoutError")


# ---- committee ----
def test_committee_aggregate_makes_no_citation_lookup():
    facts, rec = procedure("350000")  # shipped catalogue: empty routing
    sentence = one(facts, "committee")
    assert "à confirmer" in sentence.text and sentence.flags == ["to_confirm"] and sentence.rule_id is None
    assert "aucune règle d'orientation" in sentence.text
    assert "committee_routing" not in rec.citation_calls
    assert set(rec.citation_calls) == {"article_50_thresholds", "simplified_commission_invitation"}
    assert all(c.rule_id != "committee_routing" for c in facts.citations)
    assert facts.committee_undetermined is True


@pytest.mark.parametrize("reason,words", [
    ("no_routing_rule_for_stage", "aucune règle d'orientation"), ("no_matching_route", "aucune règle ne correspond"),
    ("ambiguous_routes", "plusieurs commissions"), ("routing_rule_not_confirmed", "non confirmée"),
    ("something_new", "motif non précisé"), (None, "motif non précisé")])
def test_undetermined_reason_in_words(reason, words):
    result = RuleResult(rule_id="committee_routing", value=None, formula="f", source="s", kind="legal",
                        status="to_confirm", details={"outcome": "undetermined", "reason": reason, "rules": ["r1"]})
    rec = Recorder(route_committee=lambda case: result)
    facts, _ = procedure("350000", rec=rec)
    assert words in one(facts, "committee").text
    assert "r1" not in rec.citation_calls


def routed(rule_id="route_rule", article="58", version="v1", rules=None):
    return RuleResult(rule_id="committee_routing", value="commission_x", formula="f", source="s", kind="legal",
                      status="active", details={"outcome": "routed", "reason": None, "rules": rules or [rule_id],
                                                "article": article, "version": version})


def test_committee_routed_cites_specific_rule():
    active = state("route_rule", "active", article="58", version="v1")
    rec = Recorder(route_committee=lambda case: routed(), corpus_text_id=lambda key: "fictif-decret",
                   states={"route_rule": active})
    rec.articles = {("fictif-decret", "58"): lookup("58"), ("fictif-decret", "50"): lookup("50")}
    facts, _ = procedure("350000", rec=rec)
    sentence = one(facts, "committee")
    assert sentence.text == "Commission compétente : commission_x." and sentence.flags == []
    assert sentence.rule_id == "route_rule" and sentence.label == "legal"
    assert "committee_routing" not in rec.citation_calls and "route_rule" in rec.citation_calls
    cited = [c for c in facts.citations if c.rule_id == "route_rule"]
    assert len(cited) == 1 and cited[0].version == "v1" and cited[0].version_basis == "confirmed"
    assert ("fictif-decret", "58", "v1", None) in rec.article_calls
    assert facts.committee_undetermined is False


@pytest.mark.parametrize("rule_state", [
    state("route_rule", "to_confirm", article="58"), state("route_rule", "active", article="59", version="v1")])
def test_routed_without_matching_active_rule_is_to_confirm(rule_state):
    rec = Recorder(route_committee=lambda case: routed(), states={"route_rule": rule_state})
    facts, _ = procedure("350000", rec=rec)
    assert "à confirmer" in one(facts, "committee").text and facts.committee_undetermined


# ---- status, versions ----
def test_unconfirmed_rule_sentence_has_flag_and_clause():
    facts, _ = procedure("350000")
    sentence = one(facts, "procedure")
    assert "to_confirm" in sentence.flags and "Règle non confirmée : aucune confirmation enregistrée." in sentence.text
    citation = [c for c in facts.sentences if c.kind == "citation" and c.rule_id == "article_50_thresholds"][0]
    assert "to_confirm" in citation.flags and "Règle non confirmée" in citation.text


def test_inactive_rule_flag():
    rec = Recorder(states={"article_50_thresholds": state(status="inactive")})
    facts, _ = procedure("350000", rec=rec)
    sentence = one(facts, "procedure")
    assert "inactive" in sentence.flags and "to_confirm" not in sentence.flags and "Règle inactive." in sentence.text


def test_status_clause_phrases():
    assert status_clause(state(status="active"), "fr") is None
    clause = status_clause(state(missing=["not_confirmed", "not_in_corpus", "fictitious_version"]), "fr")
    assert "article absent du texte chargé" in clause and "texte fictif" in clause
    assert clause.count("aucune confirmation enregistrée") == 1
    assert "قاعدة" in status_clause(state(), "ar")


def test_confirmed_rule_uses_confirmed_version():
    active = state(status="active", version="v2")
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {("fictif-decret", "50"): lookup(version="v2")}
    facts = cite("article_50_thresholds", active, lang="fr", as_of=AS_OF, ports=rec.ports)
    citation = facts.citations[0]
    assert (citation.version, citation.version_basis, citation.rule_status) == ("v2", "confirmed", "active")
    assert rec.article_calls == [("fictif-decret", "50", "v2", None)]
    sentence = facts.sentences[0]
    assert sentence.flags == [] and "Article 50, version v2 (version confirmée)." == sentence.text
    assert citation.excerpt == FR_TEXT


def test_unconfirmed_rule_version_basis_is_corpus():
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {("fictif-decret", "50"): lookup(version="v1")}
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports)
    assert (facts.citations[0].version, facts.citations[0].version_basis) == ("v1", "corpus_unconfirmed")
    assert rec.article_calls == [("fictif-decret", "50", None, AS_OF)]
    assert "version du corpus, non confirmée" in facts.sentences[0].text


def test_bound_text_preferred_over_rank_fallback():
    rec = Recorder(corpus_text_id=lambda key: "bound-text", list_texts=lambda: corpus("other-decree"))
    rec.articles = {("bound-text", "50"): lookup(text_id="bound-text")}
    cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports)
    assert [c[0] for c in rec.article_calls] == ["bound-text"]


def test_unbound_uses_the_single_decree_and_not_two():
    one_decree = Recorder(list_texts=lambda: corpus("lone-decree", ("a-guide", "guide")))
    one_decree.articles = {("lone-decree", "50"): lookup(text_id="lone-decree")}
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=one_decree.ports)
    assert facts.citations[0].text_id == "lone-decree"
    two = Recorder(list_texts=lambda: corpus("d1", "d2"))
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=two.ports)
    assert facts.citations[0].version_basis == "not_loaded"


def test_no_decree_is_not_loaded_with_a_remark():
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=Recorder().ports)
    citation = facts.citations[0]
    assert citation.version_basis == "not_loaded" and citation.version is None and citation.excerpt is None
    assert facts.sentences[0].text.startswith("Article 50 (texte non chargé).")
    assert facts.remarks == ["Le décret n'est pas chargé : aucune citation possible."]
    assert facts.conflicts == []


def test_rule_without_article_has_no_citation():
    facts = cite("offer_validity_legal_120", state(article=None), lang="fr", as_of=AS_OF, ports=Recorder().ports)
    assert facts.citations == [] and facts.sentences == []


def test_excerpt_language_fallback_and_cut():
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {("fictif-decret", "50"): lookup(fr=None, ar="نص " * 600)}
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports)
    citation = facts.citations[0]
    assert citation.language == "ar" and citation.excerpt.endswith(" […]")
    assert len(citation.excerpt) <= 1204 and not citation.excerpt[:-4].endswith(" ")
    assert facts.remarks == ["L'extrait est dans l'autre langue : la version dans votre langue n'est pas chargée."]
    rec.articles = {("fictif-decret", "50"): lookup(fr="x" * 1200)}
    exact = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports).citations[0]
    assert exact.excerpt == "x" * 1200
    rec.articles = {("fictif-decret", "50"): lookup(fr="mot " * 400)}
    cut = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports).citations[0]
    assert cut.excerpt == ("mot " * 300).rstrip() + " […]"


def test_fictitious_text_is_flagged():
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {("fictif-decret", "50"): lookup(fictitious=True)}
    facts = cite("article_50_thresholds", state(), lang="fr", as_of=AS_OF, ports=rec.ports)
    assert facts.fictitious_corpus and "fictitious" in facts.sentences[0].flags and facts.citations[0].fictitious


# ---- article and search ----
def test_article_found_and_unknown():
    rec = Recorder(corpus_text_id=lambda key: "fictif-decret")
    rec.articles = {("fictif-decret", "50"): lookup()}
    found = article_facts("50", lang="fr", as_of=AS_OF, ports=rec.ports)
    assert found.sentences[0].text == "Article 50, version v1 en vigueur." and found.citations[0].excerpt == FR_TEXT
    missing = article_facts("51", lang="fr", as_of=AS_OF, ports=rec.ports)
    assert missing.sentences[0].text == "Article introuvable dans la version en vigueur."
    assert article_facts("50", lang="fr", as_of=AS_OF, ports=Recorder().ports).remarks


def test_search_passes_confidential():
    rec = Recorder(search=lambda query, **kw: rec.search_calls.append({"query": query, **kw}) or [])
    search_facts("une question", lang="ar", ports=rec.ports)
    assert rec.search_calls == [{"query": "une question", "k": 3, "language": "ar", "level": "confidential"},
                                {"query": "une question", "k": 2, "language": "fr", "level": "confidential"}]


def test_an_arabic_question_on_the_french_screen_searches_the_arabic_texts_first():
    rec = Recorder(search=lambda query, **kw: rec.search_calls.append({"query": query, **kw}) or [])
    search_facts("متى يمكن فسخ الصفقة ؟", lang="fr", ports=rec.ports)
    assert [c["language"] for c in rec.search_calls] == ["ar", "fr"]
    assert all(c["level"] == "confidential" for c in rec.search_calls)


def test_search_hits_keep_their_label_and_empty_unavailable_are_said():
    hits = [hit("legal"), hit("recommendation", fictitious=True)]
    rec = Recorder(search=lambda *a, **k: hits)
    facts = search_facts("q", lang="fr", ports=rec.ports)
    assert [s.label for s in facts.sentences] == ["legal", "recommendation"]
    assert facts.sentences[1].flags == ["fictitious"] and facts.fictitious_corpus
    assert facts.sentences[0].text == "Passage proche : article 2, version v1."
    assert facts.citations[0].excerpt == FR_TEXT
    assert search_facts("q", lang="fr", ports=Recorder(search=lambda *a, **k: []).ports).sentences[0].text == \
        "Aucun passage trouvé."
    down = search_facts("q", lang="fr", ports=Recorder(search=_unavailable).ports)
    assert (down.sentences[0].kind, down.sentences[0].label) == ("search_unavailable", "internal")


# ---- tender ----
def test_legal_date_hidden_when_not_citable():
    unconfirmed = RuleResult(rule_id="offer_validity_legal_120", value=date(2026, 6, 30), formula="f", source="s",
                             kind="legal", status="to_confirm", details={"citable": False, "article": None,
                                                                         "version": None})
    facts, _ = tender(Recorder(legal_offer_validity=lambda opening: unconfirmed))
    sentence = one(facts, "tender_legal_end")
    assert sentence.text.startswith("Fin de validité légale des offres : à confirmer.")
    assert "to_confirm" in sentence.flags
    blob = json.dumps([s.model_dump() for s in facts.sentences], ensure_ascii=False, default=str)
    assert "30/06/2026" not in blob and "2026-06-30" not in blob
    assert facts.conflicts == []


def test_legal_date_shown_when_citable():
    citable = RuleResult(rule_id="offer_validity_legal_120", value=date(2026, 6, 30), formula="f", source="s",
                         kind="legal", status="active", details={"citable": True, "article": "56", "version": "v1"})
    rec = Recorder(legal_offer_validity=lambda opening: citable,
                   states={"offer_validity_legal_120": state("offer_validity_legal_120", "active", "56", "v1")})
    facts, _ = tender(rec)
    sentence = one(facts, "tender_legal_end")
    assert sentence.text == "Fin de validité légale des offres : 30/06/2026 (article 56, version v1)."
    assert sentence.flags == [] and sentence.label == "legal"


def test_tender_facts_dates_and_days_left():
    facts, _ = tender()
    assert one(facts, "tender_j120").text == "Fin de validité contractuelle des offres (J120) : 01/07/2026."
    assert one(facts, "tender_j120").label == "contractual"
    assert one(facts, "tender_days_left").text == "Jours restants avant la fin de validité : 30."
    assert one(facts, "tender_status").text == "Statut du marché : publié."
    assert one(facts, "tender_nature").text == "Nature du marché : travaux."
    no_opening, _ = tender(opening=None)
    assert "tender_j120" not in kinds(no_opening) and "tender_days_left" not in kinds(no_opening)
    assert "à confirmer" in one(no_opening, "tender_legal_end").text


def test_tender_section_has_no_confidential_value():
    secret = dict(awardee="SOCIETE SECRETE", amount_tnd=987654.321, reference="REF-CONFIDENTIELLE",
                  object="Objet confidentiel", commission_opinion="avis secret")
    rec = Recorder(tender_risk=lambda n: Risk())
    facts, _ = tender(rec, can_read_risk=True, **secret)
    blob = json.dumps([s.model_dump() for s in facts.sentences], ensure_ascii=False, default=str)
    for value in ("SECRETE", "987654", "987 654", "CONFIDENTIELLE", "confidentiel", "avis secret"):
        assert value not in blob


def test_facts_source_never_reads_the_lot_amount():
    for name in ("facts.py", "ports.py"):
        tree = ast.parse((Path(facts_module.__file__).parent / name).read_text(encoding="utf-8"))
        assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "amount_tnd"]


def test_risk_omitted_without_permission():
    calls = []
    rec = Recorder(tender_risk=lambda n: calls.append(n) or Risk())
    facts, _ = tender(rec, can_read_risk=False)
    assert calls == [] and "tender_risk" not in kinds(facts) and facts.risk_shown is False


def test_risk_flagged_simulated_when_permitted():
    calls = []
    rec = Recorder(tender_risk=lambda n: calls.append(n) or Risk())
    facts, _ = tender(rec, can_read_risk=True)
    sentence = one(facts, "tender_risk")
    assert calls == [12] and facts.risk_shown is True
    assert sentence.flags == ["simulated"] and sentence.text == "Risque d'expiration des offres : 12 % (simulé)."
    ar = tender_facts(target(), can_read_risk=True, lang="ar", as_of=AS_OF, ports=rec.ports)
    assert one(ar, "tender_risk").text.endswith("(محاكاة).") and one(ar, "tender_risk").flags == ["simulated"]
    none_risk, _ = tender(Recorder(tender_risk=lambda n: None), can_read_risk=True)
    assert "tender_risk" not in kinds(none_risk) and none_risk.risk_shown is False


def test_observed_risk_reads_constate_and_is_not_flagged():
    facts, _ = tender(Recorder(tender_risk=lambda n: ObservedRisk()), can_read_risk=True)
    sentence = one(facts, "tender_risk")
    assert sentence.text == "Risque d'expiration des offres : 100 % (constaté)." and sentence.flags == []
    assert "simulé" not in sentence.text
    ar = tender_facts(target(), can_read_risk=True, lang="ar", as_of=AS_OF,
                      ports=Recorder(tender_risk=lambda n: ObservedRisk()).ports)
    assert "(معاين)" in one(ar, "tender_risk").text and one(ar, "tender_risk").flags == []


def test_unscored_risk_has_no_qualifier():
    class Unscored:
        risk_display = "—"
    facts, _ = tender(Recorder(tender_risk=lambda n: Unscored()), can_read_risk=True)
    assert one(facts, "tender_risk").text.endswith("non calculé.") and one(facts, "tender_risk").flags == []


def test_every_tender_status_has_both_names():
    from typing import get_args

    from modules.proc_legal_assistant.texts import TEXTS
    from modules.proc_contracts.contract import TenderStatus
    for status in get_args(TenderStatus):
        names = TEXTS[f"tender_status_{status}"]
        assert names["fr"] and any("؀" <= c <= "ۿ" for c in names["ar"]), status
    facts, _ = tender(status="signed")
    assert one(facts, "tender_status").text == "Statut du marché : signé."
    odd = tender_facts(Target(tender=12, lot=lot().model_copy(update={"status": "weird"}), lots=[lot()]),
                       can_read_risk=False, lang="ar", as_of=AS_OF, ports=Recorder().ports)
    assert "حالة غير معروفة" in one(odd, "tender_status").text
