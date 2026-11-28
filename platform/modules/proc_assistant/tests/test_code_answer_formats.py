"""Format rendering in code_answer.py (#156).

Tests that render() supports short, detailed, and table formats correctly,
including fallback behavior when no items are available.
"""
import pytest

from modules.proc_assistant.code_answer import (
    render, _build_table, _split_item, _item_to_row,
    TABLE_MARKER, SHORT_MAX_ITEMS, BriefingOutput, BriefingLine
)


class TestItemToRow:
    """Helper function _item_to_row converts label + facts to tab-separated row."""

    def test_single_label(self):
        """A label with no facts becomes a single-cell row."""
        row = _item_to_row("Lot A", [])
        assert row == ["Lot A"]

    def test_label_plus_facts(self):
        """A label plus facts becomes a row with multiple cells."""
        row = _item_to_row("Lot A", ["risque", "étape 2"])
        assert row == ["Lot A", "risque", "étape 2"]

    def test_tabs_replaced_in_facts(self):
        """Tabs in facts are replaced with spaces (tab-free output)."""
        row = _item_to_row("Lot A", ["has\ttab", "normal"])
        assert row == ["Lot A", "has tab", "normal"]


class TestSplitItem:
    """Helper function _split_item parses 'label : fact1, fact2, ...' format."""

    def test_no_colon(self):
        """A line with no colon is treated as a label with no facts."""
        label, facts = _split_item("Lot A", "fr")
        assert label == "Lot A"
        assert facts == []

    def test_label_and_facts(self):
        """A line with label : fact1, fact2 is split correctly."""
        label, facts = _split_item("Lot A : risque, étape 2", "fr")
        assert label == "Lot A"
        assert facts == ["risque", "étape 2"]

    def test_arabic_separator(self):
        """Arabic text uses '، ' as the separator within the fact part."""
        label, facts = _split_item("القسط أ : خطر، مرحلة 2", "ar")
        assert label == "القسط أ"
        assert facts == ["خطر", "مرحلة 2"]

    def test_whitespace_trimming(self):
        """Facts are trimmed of leading/trailing whitespace."""
        label, facts = _split_item("Lot A :  risque  ,  étape 2  ", "fr")
        assert label == "Lot A"
        assert facts == ["risque", "étape 2"]


class TestBuildTable:
    """Helper function _build_table renders items as a §TABLE§ block."""

    def test_empty_items_returns_empty_string(self):
        """When output has no items, _build_table returns empty string."""
        output = BriefingOutput(summary="Summary", items=[])
        table = _build_table(output, "fr")
        assert table == ""

    def test_single_item_table_fr(self):
        """A single item becomes a 2-row table (header + data) in French."""
        output = BriefingOutput(
            summary="Summary",
            items=[BriefingLine(line="Lot A : risque")]
        )
        table = _build_table(output, "fr")
        lines = table.split("\n")
        assert lines[0] == TABLE_MARKER
        assert "Lot" in lines[1]  # header
        assert "Lot A" in lines[2]  # data

    def test_multiple_items_table_fr(self):
        """Multiple items are rendered as multiple data rows."""
        output = BriefingOutput(
            summary="Summary",
            items=[
                BriefingLine(line="Lot A : risque"),
                BriefingLine(line="Lot B : étape 2"),
            ]
        )
        table = _build_table(output, "fr")
        lines = table.split("\n")
        assert len(lines) >= 4  # marker + header + 2 data rows
        assert TABLE_MARKER in lines[0]

    def test_table_uses_correct_headers_ar(self):
        """Arabic tables use Arabic headers."""
        output = BriefingOutput(
            summary="ملخص",
            items=[BriefingLine(line="القسط أ : خطر")]
        )
        table = _build_table(output, "ar")
        assert "القسط" in table  # Arabic for "Lot"

    def test_row_padding(self):
        """Rows with different numbers of facts are padded to the same width."""
        output = BriefingOutput(
            summary="Summary",
            items=[
                BriefingLine(line="Lot A : risque"),
                BriefingLine(line="Lot B : étape 2, statut actif"),
            ]
        )
        table = _build_table(output, "fr")
        lines = table.split("\n")
        # All rows should have the same number of tabs
        tab_counts = [line.count("\t") for line in lines[1:]]
        assert len(set(tab_counts)) == 1, f"Inconsistent column counts: {tab_counts}"


class TestRenderShortFormat:
    """render() with fmt="short" shows at most SHORT_MAX_ITEMS items."""

    def test_short_format_respects_max_items(self):
        """When items exceed SHORT_MAX_ITEMS, only the first N are shown."""
        items = [BriefingLine(line=f"Lot {i}") for i in range(SHORT_MAX_ITEMS + 2)]
        output = BriefingOutput(summary="Summary", items=items)
        result = render(output, "fr", fmt="short")
        # Count bullets in result
        bullet_count = result.count("•")
        assert bullet_count == SHORT_MAX_ITEMS

    def test_short_format_includes_truncation_note(self):
        """When items are truncated, a note is included."""
        items = [BriefingLine(line=f"Lot {i}") for i in range(SHORT_MAX_ITEMS + 2)]
        output = BriefingOutput(summary="Summary", items=items)
        result = render(output, "fr", fmt="short")
        assert "Résumé des" in result
        assert str(SHORT_MAX_ITEMS) in result
        assert str(len(items)) in result

    def test_short_format_no_truncation_note_when_fewer_items(self):
        """When items fit, no truncation note is shown."""
        items = [BriefingLine(line=f"Lot {i}") for i in range(2)]
        output = BriefingOutput(summary="Summary", items=items)
        result = render(output, "fr", fmt="short")
        assert "Résumé des" not in result

    def test_short_format_en(self):
        """Short format in English uses English labels."""
        items = [BriefingLine(line=f"Lot {i}") for i in range(SHORT_MAX_ITEMS + 1)]
        output = BriefingOutput(summary="Summary", items=items)
        result = render(output, "en", fmt="short")
        assert "Summary of the first" in result


class TestRenderTableFormat:
    """render() with fmt="table" produces a §TABLE§ block when items exist."""

    def test_table_format_includes_marker(self):
        """Table format includes the §TABLE§ marker."""
        output = BriefingOutput(
            summary="Summary",
            items=[BriefingLine(line="Lot A : risque")]
        )
        result = render(output, "fr", fmt="table")
        assert TABLE_MARKER in result

    def test_table_format_fallback_to_bullets_when_empty(self):
        """When no items, table format falls back to standard bullets."""
        output = BriefingOutput(summary="Summary", items=[])
        result = render(output, "fr", fmt="table")
        # No table marker; just summary
        assert TABLE_MARKER not in result

    def test_table_format_with_multiple_items(self):
        """Multiple items in table format produce multiple rows."""
        output = BriefingOutput(
            summary="Summary",
            items=[
                BriefingLine(line="Lot A : risque"),
                BriefingLine(line="Lot B : étape 2"),
            ]
        )
        result = render(output, "fr", fmt="table")
        assert TABLE_MARKER in result
        # Count rows (excluding header)
        lines = result.split("\n")
        row_lines = [l for l in lines if l and l != TABLE_MARKER]
        assert len(row_lines) >= 3  # header + 2 data rows


class TestRenderDetailedFormat:
    """render() with fmt="detailed" (or None) shows all items as bullets."""

    def test_detailed_format_all_items_as_bullets(self):
        """Detailed format shows all items as bullets."""
        items = [BriefingLine(line=f"Lot {i}") for i in range(5)]
        output = BriefingOutput(summary="Summary", items=items)
        result = render(output, "fr", fmt="detailed")
        bullet_count = result.count("•")
        assert bullet_count == 5

    def test_default_format_all_items_as_bullets(self):
        """When fmt=None, all items are shown as bullets (standard behavior)."""
        items = [BriefingLine(line=f"Lot {i}") for i in range(5)]
        output = BriefingOutput(summary="Summary", items=items)
        result = render(output, "fr", fmt=None)
        bullet_count = result.count("•")
        assert bullet_count == 5


class TestRenderHeaderKey:
    """render() uses header_key to select the prefix text."""

    def test_header_key_fallback_fr(self):
        """header_key='fallback' uses the fallback text in French."""
        output = BriefingOutput(summary="Summary", items=[])
        result = render(output, "fr", header_key="fallback")
        assert "établie par le code" in result

    def test_header_key_no_model_en(self):
        """header_key='no_model' uses the no_model text in English."""
        output = BriefingOutput(summary="Summary", items=[])
        result = render(output, "en", header_key="no_model")
        assert "No local model is available" in result

    def test_header_key_rejected_ar(self):
        """header_key='rejected' uses the rejected text in Arabic."""
        output = BriefingOutput(summary="Summary", items=[])
        result = render(output, "ar", header_key="rejected")
        assert "تعذّر التحقق" in result

    def test_header_key_none_no_prefix(self):
        """header_key=None omits the prefix."""
        output = BriefingOutput(summary="Summary", items=[])
        result = render(output, "fr", header_key=None)
        assert not result.startswith("Voici")
        assert result.startswith("Summary")


class TestRenderLanguages:
    """render() correctly formats text in different languages."""

    def test_render_french(self):
        """Rendering in French produces French text."""
        output = BriefingOutput(summary="Résumé", items=[BriefingLine(line="Lot A")])
        result = render(output, "fr")
        assert "Voici" in result or "Résumé" in result

    def test_render_english(self):
        """Rendering in English produces English text."""
        output = BriefingOutput(summary="Summary", items=[BriefingLine(line="Lot A")])
        result = render(output, "en")
        assert "Here is" in result or "Summary" in result

    def test_render_arabic(self):
        """Rendering in Arabic produces Arabic text."""
        output = BriefingOutput(summary="ملخص", items=[BriefingLine(line="القسط أ")])
        result = render(output, "ar")
        # Check for presence of Arabic characters
        assert any(ord(c) > 127 for c in result)
