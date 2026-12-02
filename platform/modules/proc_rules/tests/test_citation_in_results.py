"""Every result that states a legal rule carries the article and version read, or reads to_confirm without one.

Confirmations are recorded with the test helpers against invented legal text; no rule is active in the shipped file."""
from datetime import date

import pytest

from modules.proc_rules import citations, confirmations, service
from modules.proc_rules.adapters.yaml_catalogue import Catalogue
from modules.proc_rules.confirmations import RuleConfirmation
from modules.proc_rules.contract import (
    article_50_check, days_left, deadline_for, get_deadline, legal_offer_validity,
)
from modules.proc_rules.tests.helpers import catalogue_with, invented_corpus, own_catalogue, real_catalogue, record

RID = "rule_test"
OPENING = date(2026, 8, 4)
BOUNDS = {"lower": True, "upper": True}


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def _confirmed_rule(**entry) -> Catalogue:
    """A one-rule legal catalogue (article 53) with a confirmation resolving in an invented corpus."""
    cat = own_catalogue(RID, **entry)
    text_id, version = invented_corpus(["53"], version="v7")
    record(RID, cat, text_id, version)
    return cat


def _validity(reading: str | None, confirmed: bool = True) -> Catalogue:
    cat = catalogue_with("offer_validity_legal_120", citation={"text": "decree", "article": "53"},
                         reading=reading)
    if confirmed:
        text_id, version = invented_corpus(["53"], version="v7")
        record("offer_validity_legal_120", cat, text_id, version)
    return cat


def _article_50(confirmed: bool) -> Catalogue:
    cat = catalogue_with("article_50_thresholds", bounds_inclusive=BOUNDS, procedure_below_min="below_proc",
                         procedure_above_max="above_proc")
    if confirmed:
        text_id, version = invented_corpus(["50"], version="v7")
        record("article_50_thresholds", cat, text_id, version)
    return cat


def test_no_legal_result_reads_active_without_confirmation():
    cat = real_catalogue()
    for rid in cat.legal_rules():
        cat.rule(rid)["status"] = "active"  # the file says active: no result follows it
    cat = Catalogue(cat.data)
    for rid, entry in cat.legal_rules().items():
        if rid in cat.deadlines:
            rule = get_deadline(rid, cat)
            assert rule.status == "to_confirm" and rule.article is None and rule.version is None, rid
            res = [deadline_for(rid, OPENING, cat=cat), days_left(OPENING, date(2026, 8, 1), rid, cat)]
            for r in res:
                assert r.status == "to_confirm" and r.details.get("version") is None, rid
    v = legal_offer_validity(OPENING, cat)
    assert v.status == "to_confirm" and v.details["citable"] is False and v.details["version"] is None
    assert "citation_missing" in v.flags
    a = article_50_check("works", 300_000, cat)
    assert a.status == "to_confirm" and a.details["version"] is None and a.details["article"] is None


def test_get_deadline_cites_article_and_version_when_active():
    rule = get_deadline(RID, _confirmed_rule())
    assert (rule.status, rule.article, rule.version) == ("active", "53", "v7")


def test_get_deadline_carries_no_version_when_not_active():
    cat = own_catalogue(RID)  # YAML says active, no confirmation
    rule = get_deadline(RID, cat)
    assert (rule.status, rule.article, rule.version) == ("to_confirm", None, None)


def test_deadline_for_cites_article_and_version_when_active():
    r = deadline_for(RID, OPENING, cat=_confirmed_rule(day_type="calendar"))
    assert r.status == "active" and r.value == date(2026, 8, 14)
    assert r.details["article"] == "53" and r.details["version"] == "v7"


def test_deadline_for_carries_no_version_when_not_active():
    r = deadline_for(RID, OPENING, cat=own_catalogue(RID, day_type="calendar"))
    assert r.status == "to_confirm" and "to_confirm" in r.flags
    assert r.details["article"] is None and r.details["version"] is None


def test_deadline_for_no_uniform_period_still_cites():
    r = deadline_for(RID, OPENING, cat=_confirmed_rule(days=None))
    assert r.value is None and "no_uniform_period" in r.flags
    assert r.details["article"] == "53" and r.details["version"] == "v7"


def test_days_left_cites_article_and_version_when_active():
    r = days_left(date(2026, 8, 14), date(2026, 8, 4), RID, _confirmed_rule())
    assert r.status == "active" and r.value == 10
    assert r.details == {"article": "53", "version": "v7"}


def test_days_left_carries_no_version_when_not_active():
    r = days_left(date(2026, 8, 14), date(2026, 8, 4), RID, own_catalogue(RID))
    assert r.status == "to_confirm" and r.details == {"article": None, "version": None}


def test_legal_offer_validity_cites_article_and_version_when_active():
    r = legal_offer_validity(OPENING, _validity("period"))
    assert r.status == "active" and r.flags == ["legal_reading:period"]
    assert r.details["article"] == "53" and r.details["version"] == "v7" and r.details["missing"] == []


def test_legal_offer_validity_carries_no_version_when_not_active():
    r = legal_offer_validity(OPENING, _validity("period", confirmed=False))
    assert r.status == "to_confirm" and "citation_missing" in r.flags
    assert r.details["article"] is None and r.details["version"] is None
    assert r.details["citable"] is False and r.details["missing"] == ["not_confirmed"]
    shipped = legal_offer_validity(OPENING)  # the shipped catalogue: article and reading unknown
    assert shipped.status == "to_confirm" and shipped.details["citable"] is False
    assert shipped.details["article"] is None and shipped.details["version"] is None
    assert shipped.details["contractual_rule_id"] == "offer_validity_j120"


def test_article_50_check_cites_article_and_version_when_active():
    r = article_50_check("works", 300_000, _article_50(confirmed=True))
    assert r.status == "active" and r.flags == []
    assert r.details["article"] == "50" and r.details["version"] == "v7"


def test_article_50_check_carries_no_version_when_not_active():
    r = article_50_check("works", 300_000, _article_50(confirmed=False))
    assert r.status == "to_confirm"
    assert r.details["article"] is None and r.details["version"] is None


def test_legal_offer_validity_citable_only_with_period():
    period = legal_offer_validity(OPENING, _validity("period"))
    assert period.details["citable"] is True and period.details["reading"] == "period"
    assert period.value == date(2026, 12, 2) and "120" in period.formula
    ceiling = legal_offer_validity(OPENING, _validity("ceiling"))
    assert ceiling.details["citable"] is False and ceiling.details["reading"] == "ceiling"
    unread = legal_offer_validity(OPENING, _validity("to_confirm"))  # active is impossible: reading pending
    assert unread.details["citable"] is False and unread.status == "to_confirm"
    outdated = _validity("period")  # a value edited after the confirmation voids it
    outdated.rule("offer_validity_legal_120")["days"] = 119
    assert legal_offer_validity(OPENING, Catalogue(outdated.data)).details["citable"] is False


def test_ceiling_reading_gives_no_legal_date():
    r = legal_offer_validity(OPENING, _validity("ceiling"))
    assert r.status == "active" and r.value is None
    assert r.details["citable"] is False and "legal_reading:ceiling" in r.flags
    assert r.details["article"] == "53" and r.details["version"] == "v7"  # cited, but no date
    assert "120" not in r.formula and "days" not in r.formula
    cat = _confirmed_rule(reading="ceiling", day_type="calendar")
    d = deadline_for(RID, OPENING, cat=cat)
    assert d.status == "active" and d.value is None
    assert "legal_ceiling_no_date" in d.flags and "10" not in d.formula and "days" not in d.formula
    assert d.details["article"] == "53" and d.details["version"] == "v7"
    # not confirmed: still no date from a ceiling
    assert deadline_for(RID, OPENING, cat=own_catalogue(RID, reading="ceiling")).value is None


def test_non_legal_results_unchanged():
    j = service.j120_milestones(date(2026, 8, 4))
    assert j.status == "active" and j.details == {"legal_rule_id": "offer_validity_legal_120"}
    d = deadline_for("offer_validity_j120", OPENING)
    assert d.status == "active" and d.value == date(2026, 12, 3)
    assert set(d.details) == {"days", "day_type", "suspended_days", "estimated_holidays"}
    dl = days_left(date(2026, 8, 14), date(2026, 8, 4))
    assert dl.details == {} and dl.status == "active"
    g = get_deadline("offer_validity_j120")
    assert (g.kind, g.status, g.article, g.version) == ("contractual", "active", None, None)
    e = service.evaluation_target(date(2026, 8, 19), date(2026, 11, 27))
    assert e.status == "inactive" and e.value is None and e.details == {"evaluation_days": 100, "over_target": None}
    assert get_deadline("evaluation_target").days is None  # an inactive internal rule hands out no value
    assert get_deadline("evaluation_target").status == "inactive"


def test_unverifiable_citation_makes_results_read_to_confirm(monkeypatch):
    cat = _confirmed_rule()

    def boom(*a, **k):
        raise RuntimeError("store down")

    monkeypatch.setattr(confirmations, "store", boom)
    rule = get_deadline(RID, cat)
    assert rule.status == "to_confirm" and rule.version is None
    r = deadline_for(RID, OPENING, cat=cat)
    assert r.status == "to_confirm" and r.details["version"] is None
    assert days_left(OPENING, OPENING, RID, cat).status == "to_confirm"
    assert legal_offer_validity(OPENING).status == "to_confirm"


def test_unconfirmed_ceiling_gives_no_legal_date():
    r = legal_offer_validity(OPENING, _validity("ceiling", confirmed=False))
    assert r.status == "to_confirm" and r.value is None and r.details["citable"] is False
    assert "120" not in r.formula and "days" not in r.formula
    assert deadline_for(RID, OPENING, cat=own_catalogue(RID, reading="ceiling")).value is None


@pytest.mark.parametrize("reading", ["to_confirm", None, "periode", ""])
def test_pending_reading_gives_no_legal_date(reading):
    for confirmed in (False, True):
        r = legal_offer_validity(OPENING, _validity(reading, confirmed=confirmed))
        assert r.value is None and r.details["citable"] is False and r.status == "to_confirm"
    d = deadline_for(RID, OPENING, cat=own_catalogue(RID, reading=reading))
    assert d.value is None and "legal_reading_pending" in d.flags


def test_unconfirmed_period_shows_arithmetic_never_citable():
    r = legal_offer_validity(OPENING, _validity("period", confirmed=False))
    assert r.value == date(2026, 12, 2) and r.details["citable"] is False
    assert r.status == "to_confirm" and "citation_missing" in r.flags
    d = deadline_for(RID, OPENING, cat=own_catalogue(RID, reading="period"))
    assert d.value == date(2026, 8, 14) and d.status == "to_confirm" and d.details["version"] is None


def test_health_counts_effective_statuses(monkeypatch):
    """The YAML says active for both legal rules; only the one with a matching confirmation counts as active."""
    from modules.proc_rules.service import health
    unconfirmed = {"id": "rule_a", "kind": "legal", "source": "Règle inventée", "days": 5,
                   "citation": {"text": "decree", "article": "53"}, "status": "active"}
    confirmed = {**unconfirmed, "id": "rule_b"}
    inactive = {"id": "rule_c", "kind": "internal", "source": "Règle inventée", "days": 5, "status": "inactive"}
    cat = Catalogue({"citation_texts": {"decree": "to_confirm"}, "deadlines": [unconfirmed, confirmed, inactive]})
    text_id, version = invented_corpus(["53"], version="v7", cat=cat)
    record("rule_b", cat, text_id, version, by="Personne Inventee")
    monkeypatch.setattr(service, "get_catalogue", lambda: cat)
    h = health("proc_rules")
    assert h.status == "ok" and h.details["deadlines"] == 3
    assert h.details["to_confirm"] == 1 and h.details["inactive"] == 1
    assert service._state("rule_a", cat).status == "to_confirm" and service._state("rule_b", cat).status == "active"
