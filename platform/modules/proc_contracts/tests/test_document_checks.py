"""Document file check: service, catalogue items, checklist report (#59)."""
from datetime import UTC, datetime

import pytest

from modules.proc_contracts.contract import (
    DocumentCheck, DocumentCheckChange, DocumentCheckRejected, TenderFileReport,
)
from modules.proc_contracts.service import _catalogue_items, tender_file_report, record_document_check
from modules.proc_contracts.tests.helpers import lot


# ---- helpers -----------------------------------------------------------------------------------------

def _check(n: int, item_id: str, article: str, kind: str, present: bool, note: str | None = None) -> DocumentCheck:
    return DocumentCheck(
        n=n, item_id=item_id, article=article, kind=kind, present=present,
        note=note, checked_by="agent1", checked_at=datetime.now(UTC),
    )


class FakeRepo:
    """In-memory repository stub for the document check tests."""

    def __init__(self, lots=(), checks=()):
        self._lots = list(lots)
        self._checks = list(checks)

    def list_lots(self):
        return self._lots

    def list_document_checks(self, n=None):
        if n is None:
            return list(self._checks)
        return [c for c in self._checks if c.n == n]

    def add_document_check(self, check):
        check = check.model_copy(update={"id": len(self._checks) + 1})
        self._checks.append(check)
        return check

    # satisfy the Protocol (unused in these tests)
    def list_plan(self): return []
    def replace_all(self, lots, plan): return {}
    def apply_event(self, lot, record): raise NotImplementedError
    def list_events(self, lot_id=None): return []
    def list_stored_alerts(self): return []
    def get_alert(self, alert_id): return None
    def save_alerts(self, changes): return []
    def save_alerts_with_history(self, changes): return []
    def alert_history(self, alert_id): return []
    def append_alert_history(self, alert_id, entries): return []
    def list_locations(self): return []
    def add_location(self, loc): raise NotImplementedError
    def list_plan_links(self): return []
    def add_plan_link(self, decision): raise NotImplementedError


# ---- catalogue items ---------------------------------------------------------------------------------

class TestCatalogueItems:
    def test_returns_items_for_ordinary(self):
        """Ordinary nature returns pieces and clauses."""
        items = _catalogue_items("ordinary", "fr")
        ids = [i.item_id for i in items]
        assert "cahier_des_charges" in ids
        assert "clause_penalites" in ids

    def test_filters_by_nature_simplified(self):
        """Simplified nature excludes items that only apply to ordinary/framework."""
        items_all = _catalogue_items(None, "fr")
        items_simplified = _catalogue_items("simplified", "fr")
        # Both sets include core items
        assert len(items_simplified) > 0
        ids_all = {i.item_id for i in items_all}
        ids_simplified = {i.item_id for i in items_simplified}
        # Simplified is a subset (some items may be ordinary/framework only)
        assert ids_simplified <= ids_all

    def test_unknown_nature_returns_all_items(self):
        """When nature is None, all items are returned (no filter)."""
        items_none = _catalogue_items(None, "fr")
        items_ordinary = _catalogue_items("ordinary", "fr")
        # None should include at least as many items as ordinary
        assert len(items_none) >= len(items_ordinary)

    def test_label_localisation_fr(self):
        """French labels are returned when language is 'fr'."""
        items = _catalogue_items("ordinary", "fr")
        for item in items:
            assert item.label  # never empty
            # French labels should not contain Arabic characters
            assert not any("؀" <= c <= "ۿ" for c in item.label)

    def test_label_localisation_ar(self):
        """Arabic labels are returned when language is 'ar'."""
        items = _catalogue_items("ordinary", "ar")
        has_arabic = [item for item in items if any("؀" <= c <= "ۿ" for c in item.label)]
        assert len(has_arabic) > 0

    def test_label_localisation_en(self):
        """English labels are returned when language is 'en'."""
        items = _catalogue_items("ordinary", "en")
        for item in items:
            assert item.label

    def test_all_items_start_unchecked(self):
        """Items from the catalogue have present=None (not yet checked)."""
        items = _catalogue_items("ordinary", "fr")
        assert all(item.present is None for item in items)

    def test_article_values_are_29_or_30(self):
        """Every item has article 29 (pieces) or 30 (clauses)."""
        items = _catalogue_items("ordinary", "fr")
        for item in items:
            assert item.article in ("29", "30")

    def test_kind_is_piece_or_clause(self):
        """Every item has kind 'piece' (art.29) or 'clause' (art.30)."""
        items = _catalogue_items("ordinary", "fr")
        for item in items:
            assert item.kind in ("piece", "clause")


# ---- tender_file_report ------------------------------------------------------------------------------

class TestTenderFileReport:
    def test_all_unchecked_when_no_checks(self, monkeypatch):
        """When no checks have been recorded, all items are unchecked."""
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")])
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(1, "fr")
        assert isinstance(report, TenderFileReport)
        assert report.n == 1
        assert report.nature == "ordinary"
        assert len(report.unchecked) == len(report.items)
        assert report.missing == []

    def test_present_check_is_reflected(self, monkeypatch):
        """An item checked as present appears present in the report."""
        checks = [_check(1, "cahier_des_charges", "29", "piece", present=True)]
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")], checks=checks)
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(1, "fr")
        item = next(i for i in report.items if i.item_id == "cahier_des_charges")
        assert item.present is True
        assert "cahier_des_charges" not in report.missing
        assert "cahier_des_charges" not in report.unchecked

    def test_missing_check_is_reflected(self, monkeypatch):
        """An item checked as absent appears in report.missing."""
        checks = [_check(1, "cahier_des_charges", "29", "piece", present=False)]
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")], checks=checks)
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(1, "fr")
        assert "cahier_des_charges" in report.missing
        assert "cahier_des_charges" not in report.unchecked

    def test_last_check_wins(self, monkeypatch):
        """When a check is recorded twice, the last value wins (append-only)."""
        checks = [
            _check(1, "cahier_des_charges", "29", "piece", present=False),
            _check(1, "cahier_des_charges", "29", "piece", present=True),
        ]
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")], checks=checks)
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(1, "fr")
        item = next(i for i in report.items if i.item_id == "cahier_des_charges")
        assert item.present is True  # last wins
        assert "cahier_des_charges" not in report.missing

    def test_unknown_tender_returns_unchecked_report(self, monkeypatch):
        """An unknown tender returns a report with all items unchecked (nature=None → all catalogue items)."""
        repo = FakeRepo(lots=[])
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(99, "fr")
        assert report.n == 99
        assert report.nature is None
        assert report.missing == []
        # Items are returned from the catalogue (nature=None → all items)
        assert len(report.unchecked) == len(report.items)

    def test_report_never_has_complete_flag(self, monkeypatch):
        """TenderFileReport has no 'complete' field — code never declares a file complete."""
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")])
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(1, "fr")
        assert not hasattr(report, "complete")

    def test_note_is_propagated(self, monkeypatch):
        """A note on a check is visible in the item."""
        note = "Reçu le 2026-11-28 par courrier"
        checks = [_check(1, "avis_appel_offres", "29", "piece", present=True, note=note)]
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")], checks=checks)
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        report = tender_file_report(1, "fr")
        item = next(i for i in report.items if i.item_id == "avis_appel_offres")
        assert item.note == note


# ---- record_document_check ---------------------------------------------------------------------------

class TestRecordDocumentCheck:
    def test_confirmed_check_is_stored(self, monkeypatch):
        """A confirmed check is appended to the repository."""
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")])
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        change = DocumentCheckChange(
            n=1, item_id="cahier_des_charges", article="29", kind="piece",
            present=True, checked_by="agent1", confirmed=True,
        )
        result = record_document_check(change)
        assert result.id is not None
        assert result.present is True
        assert len(repo._checks) == 1

    def test_unconfirmed_check_is_rejected(self, monkeypatch):
        """A check without confirmed=True raises DocumentCheckRejected (BF18)."""
        repo = FakeRepo(lots=[lot(1, "published", nature="ordinary")])
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        change = DocumentCheckChange(
            n=1, item_id="cahier_des_charges", article="29", kind="piece",
            present=True, checked_by="agent1", confirmed=False,
        )
        with pytest.raises(DocumentCheckRejected):
            record_document_check(change)
        assert len(repo._checks) == 0  # nothing written

    def test_unknown_tender_is_rejected(self, monkeypatch):
        """A check for an unknown tender raises DocumentCheckRejected."""
        repo = FakeRepo(lots=[])
        monkeypatch.setattr("modules.proc_contracts.service.repository", lambda: repo)
        change = DocumentCheckChange(
            n=99, item_id="cahier_des_charges", article="29", kind="piece",
            present=False, checked_by="agent1", confirmed=True,
        )
        with pytest.raises(DocumentCheckRejected, match="99"):
            record_document_check(change)
