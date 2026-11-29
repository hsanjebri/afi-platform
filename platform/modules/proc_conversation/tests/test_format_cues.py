"""Format keyword detection in questions (#156).

Tests that format keywords in FR, AR, EN and Tunisian (AEB) are recognized,
and that the last keyword wins (by position in folded text).
"""
import pytest

from modules.proc_conversation.cues import read_cues


class TestFormatDetection:
    """Format keywords are detected and stored in Cues.format."""

    def test_no_format_keyword(self):
        """A question with no format keyword has format=None."""
        cues = read_cues("Quels sont les marchés à risque ?")
        assert cues.format is None

    def test_short_french(self):
        """French short keywords: résumé, en bref, synthèse courte, etc."""
        for kw in ["résume", "en bref", "synthèse courte", "version courte"]:
            cues = read_cues(f"Quels sont les marchés à risque ? {kw}")
            assert cues.format == "short", f"Failed for {kw}"

    def test_detailed_french(self):
        """French detailed keywords: en détail, détaillé, plus de détails."""
        for kw in ["en détail", "détaillé", "plus de détails", "avec détails"]:
            cues = read_cues(f"Quels sont les marchés à risque ? {kw}")
            assert cues.format == "detailed", f"Failed for {kw}"

    def test_table_french(self):
        """French table keywords: tableau, sous forme de tableau."""
        for kw in ["tableau", "sous forme de tableau", "sous forme d'un tableau"]:
            cues = read_cues(f"Quels sont les marchés à risque ? {kw}")
            assert cues.format == "table", f"Failed for {kw}"

    def test_short_english(self):
        """English short keywords: short, briefly, in a nutshell."""
        for kw in ["short", "briefly", "in brief", "in a nutshell", "summarize"]:
            cues = read_cues(f"Which tenders are at risk? {kw}")
            assert cues.format == "short", f"Failed for {kw}"

    def test_detailed_english(self):
        """English detailed keywords: detailed, in detail, more details."""
        for kw in ["detailed", "in detail", "more details"]:
            cues = read_cues(f"Which tenders are at risk? {kw}")
            assert cues.format == "detailed", f"Failed for {kw}"

    def test_table_english(self):
        """English table keywords: as a table, in a table, tabular, table format."""
        for kw in ["as a table", "in a table", "tabular", "table format"]:
            cues = read_cues(f"Which tenders are at risk? {kw}")
            assert cues.format == "table", f"Failed for {kw}"

    def test_short_arabic(self):
        """Arabic short keywords: باختصار, بخصار, الخلاصة فقط."""
        for kw in ["باختصار", "الخلاصة فقط"]:
            cues = read_cues(f"ما هي الصفقات المعرضة للخطر ؟ {kw}")
            assert cues.format == "short", f"Failed for {kw}"

    def test_detailed_arabic(self):
        """Arabic detailed keywords: بالتفصيل, بتفصيل."""
        for kw in ["بالتفصيل", "بتفصيل"]:
            cues = read_cues(f"ما هي الصفقات المعرضة للخطر ؟ {kw}")
            assert cues.format == "detailed", f"Failed for {kw}"

    def test_table_arabic(self):
        """Arabic table keywords: في شكل جدول, بشكل جدول."""
        for kw in ["في شكل جدول", "بشكل جدول"]:
            cues = read_cues(f"ما هي الصفقات المعرضة للخطر ؟ {kw}")
            assert cues.format == "table", f"Failed for {kw}"

    def test_last_format_wins(self):
        """When multiple format keywords are present, the last one (by position) wins."""
        # "résumé" at position 0, "tableau" at position N → "tableau" wins
        cues = read_cues("résumé quels sont les marchés à risque en tableau ?")
        assert cues.format == "table"

    def test_format_case_insensitive(self):
        """Format keywords are matched case-insensitively."""
        cues = read_cues("Quels sont les marchés à risque ? TABLEAU")
        assert cues.format == "table"

    def test_format_with_numbers(self):
        """Format detection doesn't interfere with number detection."""
        cues = read_cues("marche 15 en résumé")
        assert cues.format == "short"
        assert cues.tenders == (15,)
