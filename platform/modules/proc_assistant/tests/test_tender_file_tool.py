"""Tool: tender_file_check — missing pieces and clauses (art. 29 and 30, #59)."""
import pytest

from modules.proc_assistant.tools import tender_file_check, BriefingOutput
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import DocumentCheckItem, TenderFileReport


# ---- helpers -----------------------------------------------------------------------------------------

def _item(item_id: str, article: str, kind: str, label: str, present) -> DocumentCheckItem:
    return DocumentCheckItem(item_id=item_id, article=article, kind=kind, label=label, present=present)


def _report(n: int, nature: str | None, items: list, missing: list, unchecked: list) -> TenderFileReport:
    return TenderFileReport(n=n, nature=nature, items=items, missing=missing, unchecked=unchecked)


# ---- tests -------------------------------------------------------------------------------------------

class TestTenderFileCheckTool:
    def test_all_present_gives_ok_summary(self, monkeypatch):
        """When all items are present, summary says the file is complete."""
        items = [
            _item("cahier_des_charges", "29", "piece", "Cahier des charges", True),
            _item("clause_penalites", "30", "clause", "Pénalité de retard", True),
        ]
        report = _report(1, "ordinary", items, missing=[], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert isinstance(out, BriefingOutput)
        assert "présentes" in out.summary or "present" in out.summary

    def test_missing_items_in_summary(self, monkeypatch):
        """When items are missing, their count appears in the summary."""
        items = [
            _item("cahier_des_charges", "29", "piece", "Cahier des charges", False),
            _item("clause_penalites", "30", "clause", "Pénalité de retard", True),
        ]
        report = _report(1, "ordinary", items, missing=["cahier_des_charges"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert "1" in out.summary
        assert len(out.items) == 2

    def test_missing_item_line_contains_manquant(self, monkeypatch):
        """A missing item's line contains the MANQUANT marker."""
        items = [_item("cahier_des_charges", "29", "piece", "Cahier des charges", False)]
        report = _report(1, "ordinary", items, missing=["cahier_des_charges"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert any("MANQUANT" in item.line for item in out.items)

    def test_unchecked_item_in_summary(self, monkeypatch):
        """When items are unchecked, the summary mentions it."""
        items = [_item("cahier_des_charges", "29", "piece", "Cahier des charges", None)]
        report = _report(1, "ordinary", items, missing=[], unchecked=["cahier_des_charges"])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert "non encore" in out.summary or "not yet" in out.summary

    def test_article_reference_in_line(self, monkeypatch):
        """Each item line contains its article reference."""
        items = [_item("cahier_des_charges", "29", "piece", "Cahier des charges", False)]
        report = _report(1, "ordinary", items, missing=["cahier_des_charges"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert any("art. 29" in item.line for item in out.items)

    def test_empty_catalogue_gives_empty_summary(self, monkeypatch):
        """When no items in catalogue, summary says so."""
        report = _report(1, "ordinary", [], missing=[], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert out.items == []
        assert "catalogue" in out.summary or "فهرس" in out.summary

    def test_unknown_tender_handled(self, monkeypatch):
        """An exception from tender_file_report gives a not-found message."""
        def boom(n, lang="fr"):
            raise RuntimeError("tender not found")
        monkeypatch.setattr(contracts, "tender_file_report", boom)
        out = tender_file_check(tender=99, language="fr")
        assert "99" in out.summary
        assert out.items == []

    def test_note_appears_in_line(self, monkeypatch):
        """A note on a checked item appears in the output line."""
        items = [_item("cahier_des_charges", "29", "piece", "Cahier des charges", False)]
        items[0] = items[0].model_copy(update={"note": "Reçu le 2026-11-28"})
        report = _report(1, "ordinary", items, missing=["cahier_des_charges"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert any("2026-11-28" in item.line for item in out.items)

    def test_arabic_output(self, monkeypatch):
        """Arabic language produces Arabic markers."""
        items = [_item("cahier_des_charges", "29", "piece", "دفتر الشروط", False)]
        report = _report(1, "ordinary", items, missing=["cahier_des_charges"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="ar": report)
        out = tender_file_check(tender=1, language="ar")
        # Summary in Arabic contains Arabic characters
        assert any("؀" <= c <= "ۿ" for c in out.summary)
        # Missing marker is Arabic
        assert any("ناقص" in item.line for item in out.items)

    def test_english_output(self, monkeypatch):
        """English language produces English markers."""
        items = [_item("cahier_des_charges", "29", "piece", "Tender specifications", False)]
        report = _report(1, "ordinary", items, missing=["cahier_des_charges"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="en": report)
        out = tender_file_check(tender=1, language="en")
        assert "MISSING" in out.items[0].line or "missing" in out.summary

    def test_output_is_briefing_output(self, monkeypatch):
        """The tool always returns a BriefingOutput."""
        items = [_item("cahier_des_charges", "29", "piece", "Cahier des charges", True)]
        report = _report(1, "ordinary", items, missing=[], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        assert isinstance(out, BriefingOutput)
        assert isinstance(out.summary, str) and out.summary

    def test_no_bidder_name_or_amount_in_output(self, monkeypatch):
        """The tool never echoes a bidder name, amount or awardee."""
        items = [
            _item("cahier_des_charges", "29", "piece", "Cahier des charges", True),
            _item("clause_penalites", "30", "clause", "Pénalité de retard", False),
        ]
        report = _report(1, "ordinary", items, missing=["clause_penalites"], unchecked=[])
        monkeypatch.setattr(contracts, "tender_file_report", lambda n, lang="fr": report)
        out = tender_file_check(tender=1, language="fr")
        full_text = out.summary + " ".join(i.line for i in out.items)
        # No bidder-like patterns
        assert "titulaire" not in full_text.lower()
        assert "awardee" not in full_text.lower()
