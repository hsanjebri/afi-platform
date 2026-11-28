"""Stored alerts are re-checked against the rules at read time: a legal reference or an `active` legal status
that the rule no longer has is not shown. Invented tenders, invented legal text, a temporary catalogue file."""
import copy
import os
import shutil
import uuid
from datetime import timedelta

import pytest
import yaml

from kernel.config import get_settings
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import LegalReference
from modules.proc_contracts.service import acknowledge_alert, list_alerts, list_stored_alerts, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.audit import contract as audit
from modules.proc_legal import contract as legal
from modules.proc_rules import contract as rules

J120 = "offer_validity_legal_120"
ART72 = "control_commission_opinion"
PERSON = "Personne Inventee"


def corpus() -> tuple[str, str]:
    """An invented, non-fictitious decree holding articles 51 and 72 (placeholder sentences, not decree text)."""
    text_id = f"reel-test-{uuid.uuid4().hex[:8]}"
    legal.import_source(legal.LegalSource(
        text_id=text_id, title="Texte inventé pour un test", rank="decree", label="legal", version="v1",
        effective_date="2020-01-01", language="fr", fictitious=False,
        articles=[legal.SourceArticle(key=k, heading=f"Article {k}", text="Phrase inventée pour un test.")
                  for k in ("51", "72")]))
    return text_id, "v1"


class Catalogue:
    """The shipped catalogue copied to a temporary file the loader reads through RASSED_RULES_FILE."""

    def __init__(self, tmp_path, monkeypatch, text_id: str, reading: str = "period"):
        shipped = yaml.safe_load(get_settings().rules_path.read_text(encoding="utf-8"))
        self.data = copy.deepcopy(shipped)
        self.path = tmp_path / "rules.yaml"
        for sibling in get_settings().rules_path.parent.glob("holidays*.yaml"):  # read beside the rules file
            shutil.copy(sibling, tmp_path / sibling.name)
        self.monkeypatch = monkeypatch
        self.data["citation_texts"]["decree"] = text_id  # the decree is bound to the invented text
        self.entry(J120).update({"citation": {"text": "decree", "article": "51"}, "reading": reading})
        self.entry(ART72)["citation"] = {"text": "decree", "article": "72"}
        self.write()

    def entry(self, rule_id: str) -> dict:
        return next(d for d in self.data["deadlines"] if d["id"] == rule_id)

    def write(self) -> None:
        self.path.write_text(yaml.safe_dump(self.data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.monkeypatch.setenv("RASSED_RULES_FILE", str(self.path))
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))  # the loader reloads on mtime
        get_settings.cache_clear()


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    text_id, version = corpus()
    cat = Catalogue(tmp_path, monkeypatch, text_id)
    cat.text_id, cat.version = text_id, version
    yield cat
    monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
    get_settings.cache_clear()


def confirm(cat: Catalogue, rule_id: str) -> None:
    confirmation, state = rules.confirm_rule(rule_id, cat.text_id, cat.version, PERSON, attested=True)
    assert state.status == "active"


def repo_with_both_alerts() -> InMemoryRepository:
    """One lot whose J120 is 3 days away, one lot whose art. 72 opinion is due in 2 days."""
    return InMemoryRepository([
        lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=3 - 110),
        lot(2, "under_evaluation", opening=-60, sent_for_evaluation=-50, commission_file_complete=-18)])


def stored(repo, milestone: str):
    (alert,) = [a for a in list_stored_alerts(repo=repo) if a.milestone == milestone]
    return alert


def snapshot(repo):
    return repo.list_stored_alerts(), list(repo.history)


def test_valid_confirmation_keeps_the_reference(catalogue):
    confirm(catalogue, J120)
    confirm(catalogue, ART72)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    j120, art72 = stored(repo, "j120"), stored(repo, ART72)
    assert j120.legal_reference is not None
    assert (j120.legal_reference.article, j120.legal_reference.version) == ("51", "v1")
    assert "120 jours légaux, art. 51, v1" in j120.message
    assert art72.rule_status == "active" and "active" in art72.flags


def test_voided_confirmation_drops_stored_legal_reference(catalogue):
    confirm(catalogue, J120)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    assert stored(repo, "j120").legal_reference is not None            # the sync stored it
    kept = stored(repo, "j120").message
    before = snapshot(repo)

    catalogue.entry(J120)["days"] = 121                                 # the confirmation is now void
    catalogue.write()
    shown = stored(repo, "j120")                                        # read, no sync

    assert shown.legal_reference is None
    assert "jours légaux" not in shown.message and "art. 51" not in shown.message
    assert shown.message.startswith("AO 1 : J120") and shown.message.endswith("fin de validité des offres.")
    assert snapshot(repo) == before                                     # reading wrote nothing
    raw = next(a for a in repo.list_stored_alerts() if a.milestone == "j120")
    assert raw.legal_reference is not None and "jours légaux" in raw.message


def test_voided_confirmation_demotes_stored_legal_status(catalogue):
    confirm(catalogue, ART72)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    art72 = stored(repo, ART72)
    assert art72.rule_status == "active" and "active" in art72.flags
    before = snapshot(repo)

    catalogue.entry(ART72)["days"] = 21
    catalogue.write()
    shown = stored(repo, ART72)

    assert shown.rule_status == "to_confirm"
    assert "to_confirm" in shown.flags and "active" not in shown.flags
    assert snapshot(repo) == before
    raw = next(a for a in repo.list_stored_alerts() if a.milestone == ART72)
    assert raw.rule_status == "active"                                  # the stored row keeps what it held


def test_confirmed_ceiling_shows_no_legal_date(tmp_path, monkeypatch):
    text_id, version = corpus()
    cat = Catalogue(tmp_path, monkeypatch, text_id, reading="ceiling")
    cat.text_id, cat.version = text_id, version
    confirm(cat, J120)                                                  # confirmed and active, but a ceiling
    assert rules.legal_offer_validity(AS_OF).details["citable"] is False
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)

    for alert in repo.list_stored_alerts() + list_stored_alerts(repo=repo) + list_alerts(AS_OF, repo=repo):
        assert alert.legal_reference is None
        assert "jours légaux" not in alert.message
    assert any(a.milestone == "j120" for a in list_stored_alerts(repo=repo))   # the J120 alert still exists
    monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
    get_settings.cache_clear()


def test_stored_reference_is_dropped_when_the_rule_reads_ceiling(tmp_path, monkeypatch):
    """A reference stored while the reading was period is not shown once the catalogue says ceiling."""
    text_id, version = corpus()
    cat = Catalogue(tmp_path, monkeypatch, text_id, reading="ceiling")
    cat.text_id, cat.version = text_id, version
    confirm(cat, J120)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    raw = next(a for a in repo.list_stored_alerts() if a.milestone == "j120")
    planted = raw.model_copy(update={"legal_reference": LegalReference(
        rule_id=J120, due=AS_OF + timedelta(days=3), kind="legal", rule_status="active", source="invention",
        article="51", version="v1")})
    repo.save_alerts([(planted, [])])
    assert stored(repo, "j120").legal_reference is None
    monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
    get_settings.cache_clear()


def test_acknowledged_alert_is_returned_in_its_current_view(catalogue):
    confirm(catalogue, J120)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    j120 = stored(repo, "j120")
    catalogue.entry(J120)["days"] = 121
    catalogue.write()
    done = acknowledge_alert(j120.id, "Responsable achats", repo=repo)
    assert done.status == "acknowledged" and done.legal_reference is None and "jours légaux" not in done.message


def test_store_error_at_read_time_demotes_and_does_not_raise(catalogue, monkeypatch):
    confirm(catalogue, J120)
    confirm(catalogue, ART72)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)

    class Broken:
        def list(self, rule_id=None):
            raise RuntimeError("store down")

        def add(self, confirmation):
            raise RuntimeError("store down")

    monkeypatch.setattr("modules.proc_rules.confirmations.store", lambda: Broken())
    j120, art72 = stored(repo, "j120"), stored(repo, ART72)
    assert j120.legal_reference is None and "jours légaux" not in j120.message
    assert art72.rule_status == "to_confirm" and "active" not in art72.flags


def test_corpus_error_at_read_time_demotes_and_does_not_raise(catalogue, monkeypatch):
    confirm(catalogue, J120)
    confirm(catalogue, ART72)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)

    def down(*args, **kwargs):
        raise RuntimeError("corpus down")

    monkeypatch.setattr(legal, "get_article", down)
    j120, art72 = stored(repo, "j120"), stored(repo, ART72)
    assert j120.legal_reference is None and "jours légaux" not in j120.message
    assert art72.rule_status == "to_confirm" and "active" not in art72.flags


def test_reference_stored_on_another_version_is_not_shown(catalogue):
    """Reconfirmed on a newer version of the same text: the reference stored for the old version is not shown."""
    confirm(catalogue, J120)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    assert stored(repo, "j120").legal_reference.version == "v1"
    legal.import_source(legal.LegalSource(
        text_id=catalogue.text_id, title="Texte inventé pour un test", rank="decree", label="legal", version="v2",
        effective_date="2021-01-01", language="fr", fictitious=False,
        articles=[legal.SourceArticle(key=k, heading=f"Article {k}", text="Phrase inventée, autre version.")
                  for k in ("51", "72")]))
    _, state = rules.confirm_rule(J120, catalogue.text_id, "v2", PERSON, attested=True)
    assert state.status == "active" and state.version == "v2"
    before = snapshot(repo)

    shown = stored(repo, "j120")                                        # read, no sync
    assert shown.legal_reference is None or shown.legal_reference.version == "v2"
    assert "v1" not in shown.message and "jours légaux" not in shown.message
    assert snapshot(repo) == before


def test_audit_entry_after_a_voiding_cites_no_stale_reference(catalogue):
    confirm(catalogue, J120)
    confirm(catalogue, ART72)
    repo = repo_with_both_alerts()
    sync_alerts(AS_OF, repo)
    j120, art72 = stored(repo, "j120"), stored(repo, ART72)
    assert j120.legal_reference is not None and art72.rule_status == "active"

    catalogue.entry(J120)["days"] = 121                                 # both confirmations are now void
    catalogue.entry(ART72)["days"] = 21
    catalogue.write()
    acknowledge_alert(j120.id, "Responsable achats", repo=repo)
    acknowledge_alert(art72.id, "Responsable achats", repo=repo)

    def acknowledged(alert_id: int):
        (event,) = [e for e in audit.list_events(f"alert:{alert_id}") if e.action == "proc_contracts.alert_acknowledged"]
        return event

    assert not [s for s in acknowledged(j120.id).sources if s.kind == "article"]   # no legal source any more
    assert acknowledged(art72.id).details["rule_status"] == "to_confirm"
    assert "active" not in acknowledged(art72.id).details["flags"]
