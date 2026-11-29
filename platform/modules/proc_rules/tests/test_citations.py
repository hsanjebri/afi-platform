"""Citation state: a legal rule reads active only when a confirmation resolves in the corpus to a real version."""
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kernel.config import get_settings
from modules.proc_legal import contract as legal
from modules.proc_rules import citations, confirmations
from modules.proc_rules.adapters.yaml_catalogue import Catalogue, get_catalogue
from modules.proc_rules.citations import citation_state, effective_status
from modules.proc_rules.confirmations import RuleConfirmation
from modules.proc_rules.tests.helpers import (
    bind_text, catalogue_with, invented_corpus, own_catalogue, real_catalogue, record, write_catalogue,
)

FIXTURES = Path(__file__).parents[2] / "proc_legal" / "tests" / "fixtures"  # invented, fictitious texts
RID = "rule_test"


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()  # corpus text ids are unique per test, so the memory corpus needs no reset
    yield
    citations.clear_cache()


def test_legal_rule_reads_to_confirm_unless_citation_resolves():
    cat = real_catalogue()
    ids = list(cat.legal_rules())
    assert ids
    for rid in ids:  # the file says active: the code does not follow it
        cat.rule(rid)["status"] = "active"
    text_id, version = invented_corpus(["53", "50"])
    for rid in ids:
        assert effective_status(rid, cat) == "to_confirm"  # no row
    for rid in ids:
        entry = cat.rule(rid)
        for tid, ver, art in (("texte-inconnu", "v1", None), (text_id, "v9", None), (text_id, version, "999")):
            record(rid, cat, tid, ver, article=art)
        # none of these three rows resolves: unknown text, absent version, absent article
        assert effective_status(rid, cat) == "to_confirm", rid
        assert entry["status"] == "active"


def test_unresolvable_row_never_activates_a_pending_free_rule():
    # the same rules and citations as the shipped catalogue, with the decree fields settled, so only the corpus decides
    real = real_catalogue()
    text_id, version = invented_corpus(sorted({(e.get("citation") or {}).get("article") or "53"
                                                   for e in real.legal_rules().values()}))
    for rid, entry in real.legal_rules().items():
        article = (entry.get("citation") or {}).get("article") or "53"
        cat = own_catalogue(rid, citation={"text": "decree", "article": article})
        assert effective_status(rid, cat) == "to_confirm"  # no row
        for tid, ver in (("texte-inconnu", "v1"), (text_id, "v9")):
            confirmations.store().add(RuleConfirmation(
                rule_id=rid, fingerprint=citation_state(rid, cat).fingerprint, text_id=tid, article=article,
                version=ver, confirmed_by="Agent de test", confirmed_at=datetime.now(UTC)))
            assert effective_status(rid, cat) == "to_confirm", (rid, tid, ver)
        record(rid, cat, text_id, version)
        assert effective_status(rid, cat) == "active", rid  # the row that does resolve is the effective one


def test_confirmed_rule_reads_active_with_version():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    row = record(RID, cat, text_id, version)
    state = citation_state(RID, cat)
    assert state.status == "active" and state.kind == "legal" and state.missing == []
    assert (state.article, state.version, state.text) == ("53", "v1", "decree")
    assert state.effective_date.isoformat() == "2020-01-01"
    assert state.confirmation == row
    assert effective_status(RID, cat) == "active"


def test_fictitious_version_never_activates():
    source, _ = legal.load_source_file(FIXTURES / "fictif_decret_v1_fr.yaml")
    legal.import_source(source)
    cat = own_catalogue(citation={"text": "decree", "article": "50"})
    record(RID, cat, "fictif-decret-achats", "v1")
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["fictitious_version"]
    assert state.version is None and state.effective_date is None
    # the same invented text, flagged not fictitious, does confirm: the flag alone decides
    text_id, version = invented_corpus(["50"], fictitious=False)
    record(RID, cat, text_id, version)
    assert effective_status(RID, cat) == "active"


def test_guide_cannot_confirm_a_legal_rule():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], rank="guide", label="recommendation")
    record(RID, cat, text_id, version)
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["not_a_legal_text"]
    text_id, version = invented_corpus(["53"], rank="circular", label="legal")  # legal label, rank not accepted
    record(RID, cat, text_id, version)
    assert citation_state(RID, cat).missing == ["not_a_legal_text"]


@pytest.mark.parametrize("rank", ["law", "decree", "order"])
def test_accepted_ranks_activate(rank):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], rank=rank)
    record(RID, cat, text_id, version)
    assert effective_status(RID, cat) == "active"


def test_changing_a_rule_value_voids_its_confirmation():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    record(RID, cat, text_id, version)
    assert effective_status(RID, cat) == "active"
    changed = own_catalogue(days=11)  # one value differs
    state = citation_state(RID, changed)
    assert state.status == "to_confirm" and state.missing == ["confirmation_outdated"]
    assert state.confirmation is not None  # the latest seen is reported
    other_article = own_catalogue(citation={"text": "decree", "article": "54"})
    assert citation_state(RID, other_article).missing == ["confirmation_outdated"]
    assert effective_status(RID, cat) == "active"  # the original entry still matches


def test_row_for_another_article_does_not_confirm():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53", "54"])
    record(RID, cat, text_id, version, article="54")  # right fingerprint, article differs from the citation
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["confirmation_outdated"]


def test_pending_field_blocks_activation():
    cat = own_catalogue(reading="period", bounds_note="to_confirm")
    text_id, version = invented_corpus(["53"])
    record(RID, cat, text_id, version)
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["pending_fields"]
    assert state.pending_fields == ["bounds_note"]


@pytest.mark.parametrize("bad", [None, "periode", "", 3])
def test_invalid_reading_reads_to_confirm(bad):
    cat = own_catalogue(reading=bad)
    text_id, version = invented_corpus(["53"])
    record(RID, cat, text_id, version)
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and "pending_fields" in state.missing
    assert state.reading is None and "reading" in state.pending_fields


def test_valid_readings_are_reported_and_confirmable():
    for reading in ("period", "ceiling"):
        cat = own_catalogue(reading=reading)
        text_id, version = invented_corpus(["53"])
        record(RID, cat, text_id, version)
        state = citation_state(RID, cat)
        assert (state.status, state.reading) == ("active", reading)


def test_missing_or_invalid_article_reads_to_confirm():
    for article in (None, "", "Art. cinquante", "0"):
        cat = own_catalogue(citation={"text": "decree", "article": article})
        text_id, version = invented_corpus(["53"])
        record(RID, cat, text_id, version, article="53")
        state = citation_state(RID, cat)
        assert state.status == "to_confirm" and "citation_article_missing" in state.missing
        assert state.article is None


def test_unverifiable_citation_reads_to_confirm(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"])
    record(RID, cat, text_id, version)
    assert effective_status(RID, cat) == "active"

    def boom(*a, **k):
        raise RuntimeError("corpus down")

    monkeypatch.setattr(legal, "get_article", boom)
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["citation_unverifiable"]
    assert state.version is None and state.effective_date is None
    monkeypatch.undo()

    class Broken:
        def list(self, rule_id=None):
            raise OSError("table absent")

        def add(self, c):
            raise OSError("table absent")

    monkeypatch.setattr(confirmations, "store", lambda: Broken())
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["citation_unverifiable"]


def test_inactive_catalogue_status_wins():
    cat = own_catalogue(status="inactive_until_afi_note")
    text_id, version = invented_corpus(["53"])
    record(RID, cat, text_id, version)
    state = citation_state(RID, cat)
    assert state.status == "inactive" and state.catalogue_status == "inactive" and state.missing == []


def test_non_legal_rules_keep_catalogue_status():
    # an internal rule never reads the catalogue's status: `active` in the YAML is ignored (#62)
    for kind, raw, expected in (("internal", "active", "inactive"), ("contractual", "to_confirm", "to_confirm"),
                                ("internal", "inactive_until_x", "inactive"), ("recommendation", "active", "active")):
        cat = own_catalogue(kind=kind, status=raw)
        del cat.deadline(RID)["citation"]  # a rule that carries a citation is read as a legal rule, whatever its kind
        state = citation_state(RID, cat)
        assert (state.status, state.kind, state.missing, state.version) == (expected, kind, [], None)
        assert ("yaml_status_ignored" in state.flags) == (kind == "internal" and raw == "active")
    real = real_catalogue()
    assert effective_status("evaluation_target", real) == "inactive"
    assert effective_status("late_penalty", real) == "active"
    assert citation_state("late_penalty", real).kind == "contractual"


def test_latest_matching_confirmation_is_used():
    cat = own_catalogue()
    good, version = invented_corpus(["53"])
    fict, _ = invented_corpus(["53"], fictitious=True)
    first = record(RID, cat, good, version, by="Premiere Personne")
    assert effective_status(RID, cat) == "active"
    stray = record(RID, cat, fict, version, by="Seconde Personne", bind=False)  # not the mapped text: never counts
    state = citation_state(RID, cat)
    assert state.status == "active" and state.confirmation == first and stray.id > first.id
    third = record(RID, cat, good, version, by="Troisieme Personne")
    state = citation_state(RID, cat)
    assert state.status == "active" and state.confirmation == third


def test_confirmation_on_another_text_with_the_same_article_never_activates():
    """The mapping names the cited text: a row on any other text that holds the same article number does not count."""
    cat = own_catalogue()
    cited, version = invented_corpus(["53"], cat=cat)
    unrelated, _ = invented_corpus(["53"])  # a real, non-fictitious text with an article 53, not the cited one
    row = record(RID, cat, unrelated, version, bind=False)
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["confirmation_outdated"]
    assert state.confirmation == row and state.version is None
    record(RID, cat, cited, version, bind=False)
    assert effective_status(RID, cat) == "active"


def test_pending_or_missing_mapping_reads_to_confirm_whatever_the_rows():
    text_id, version = invented_corpus(["53"])
    for mapping in ("to_confirm", None, "Texte Inconnu", 7, "", "-bad"):
        cat = own_catalogue()
        record(RID, cat, text_id, version)  # a resolving row on the text, then the mapping is spoilt
        cat.data["citation_texts"]["decree"] = mapping
        state = citation_state(RID, cat)
        assert state.status == "to_confirm" and "citation_text_unbound" in state.missing, mapping
        assert state.version is None
    for data in ({}, {"citation_texts": "decree"}, {"citation_texts": {"spec": text_id}}):
        cat = own_catalogue()
        record(RID, cat, text_id, version)
        cat.data.pop("citation_texts")
        cat.data.update(data)
        assert effective_status(RID, cat) == "to_confirm"


def test_changing_the_mapping_voids_nothing_but_the_old_text_no_longer_counts():
    cat = own_catalogue()
    first, version = invented_corpus(["53"])
    second, _ = invented_corpus(["53"])
    row = record(RID, cat, first, version)
    assert effective_status(RID, cat) == "active"
    bind_text(cat, second)  # remapped: the row (same fingerprint) is still stored but is on another text
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["confirmation_outdated"] and state.confirmation == row
    bind_text(cat, first)  # mapped back: the same row counts again, nothing was voided
    assert effective_status(RID, cat) == "active"
    assert confirmations.store().list(RID) == [row]


@pytest.mark.parametrize("spelled", ["Legal", "legal ", " legal", "LEGAL", "légal", "", None, 3, "recommendation"])
def test_a_rule_with_a_citation_reads_to_confirm_whatever_its_spelled_kind(spelled):
    cat = own_catalogue(kind=spelled, status="active")
    text_id, version = invented_corpus(["53"], cat=cat)
    assert effective_status(RID, cat) == "to_confirm"  # no confirmation at all
    record(RID, cat, text_id, version)
    state = citation_state(RID, cat)
    assert state.status == "to_confirm" and state.missing == ["kind_invalid"]


def test_a_rule_without_kind_reads_to_confirm_and_a_citation_makes_it_legal():
    cat = own_catalogue(status="active")
    del cat.deadline(RID)["kind"]
    text_id, version = invented_corpus(["53"], cat=cat)
    record(RID, cat, text_id, version)
    assert RID in cat.legal_rules()
    state = citation_state(RID, cat)
    assert (state.kind, state.status, state.missing) == ("legal", "to_confirm", ["kind_invalid"])


def test_unknown_rule_is_a_key_error():
    with pytest.raises(KeyError):
        citation_state("no_such_rule", own_catalogue())


def test_state_never_raises_for_a_row_in_the_future_or_odd_version():
    cat = own_catalogue()
    text_id, _ = invented_corpus(["53"], cat=cat)
    store = confirmations.store()
    store.add(RuleConfirmation(rule_id=RID, fingerprint=citation_state(RID, cat).fingerprint, text_id=text_id,
                               article="53", version="v7", confirmed_by="Agent de test",
                               confirmed_at=datetime(2999, 1, 1, tzinfo=UTC)))
    assert citation_state(RID, cat).missing == ["not_in_corpus"]


def test_shipped_catalogue_activates_no_legal_rule():
    cat = get_catalogue()
    assert {rid: effective_status(rid, cat) for rid in cat.legal_rules()} == {
        rid: "to_confirm" for rid in cat.legal_rules()}


def test_shipped_rule_confirmable_only_through_the_real_loader(tmp_path, monkeypatch):
    data = real_catalogue().data
    write_catalogue(tmp_path, monkeypatch, data)
    try:
        cat = get_catalogue()
        rid = "tender_publication_period"
        text_id, version = invented_corpus(["53"])
        assert effective_status(rid, cat) == "to_confirm"
        record(rid, cat, text_id, version)
        assert cat.rule(rid)["status"] == "to_confirm"
        assert effective_status(rid, cat) == "active"
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_db_mode_caches_positive_resolutions_only(monkeypatch):
    monkeypatch.setenv("RULES_STORE", "db")
    get_settings.cache_clear()
    calls = {"list": 0, "get": 0}
    rows: list[RuleConfirmation] = []

    class Counting:
        def list(self, rule_id=None):
            calls["list"] += 1
            return list(rows)

    real_get = legal.get_article

    def counting_get(*a, **k):
        calls["get"] += 1
        return real_get(*a, **k)

    monkeypatch.setattr(confirmations, "store", lambda: Counting())
    monkeypatch.setattr(legal, "get_article", counting_get)
    try:
        cat = own_catalogue()
        fp = citation_state(RID, cat).fingerprint
        text_id, version = invented_corpus(["53"], cat=cat)
        row = RuleConfirmation(id=1, rule_id=RID, fingerprint=fp, text_id=text_id, article="53", version=version,
                               confirmed_by="Agent de test", confirmed_at=datetime.now(UTC))
        assert effective_status(RID, cat) == "to_confirm"  # snapshot: empty
        rows.append(row)
        assert effective_status(RID, cat) == "to_confirm" and calls["list"] == 1  # still the 30 s snapshot
        citations.clear_cache()
        assert effective_status(RID, cat) == "active"
        assert effective_status(RID, cat) == "active"
        assert calls["get"] == 1  # the positive resolution is kept
        rows.clear()
        rows.append(row.model_copy(update={"text_id": "texte-inconnu"}))
        bind_text(cat, "texte-inconnu")  # the mapping names a text the corpus does not hold
        citations.clear_cache()
        assert effective_status(RID, cat) == "to_confirm"
        assert effective_status(RID, cat) == "to_confirm"
        assert calls["get"] == 3  # both negative answers went to the corpus: never cached
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_catalogue_with_helper_changes_one_rule():
    cat = catalogue_with("offer_validity_legal_120", days=121)
    assert cat.rule("offer_validity_legal_120")["days"] == 121
    assert real_catalogue().rule("offer_validity_legal_120")["days"] == 120
    assert isinstance(cat, Catalogue)
