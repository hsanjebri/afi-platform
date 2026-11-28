"""Tesseract parsing, measures, probe and page read, with fake tools (no system package)."""
import time
from dataclasses import replace
from pathlib import Path

import pytest

from modules.ocr import tesseract
from modules.ocr.contract import (
    DEFAULT_LIMITS,
    OcrEngineFailed,
    OcrEngineUnavailable,
    OcrLimits,
)
from modules.ocr.protocol import WorkerPage
from modules.ocr.tests import fake_tools

HEADER = "\t".join(tesseract.TSV_COLUMNS)


def _row(level: int, conf: float | str, text: str) -> str:
    return "\t".join([str(level), "1", "1", "1", "1", "1", "0", "0", "10", "10", str(conf), text])


def _tsv(*rows: str) -> str:
    return "\n".join([HEADER, *rows]) + "\n"


def _page(number: int, text: str, confidence: float) -> WorkerPage:
    empty = not text.strip()
    return WorkerPage(number=number, text=text, confidence=confidence, word_count=0 if empty else 1,
                      script="latin", empty=empty, truncated=False, needs_review=False)


def _tools(resolve) -> dict:
    return {"tesseract": resolve("tesseract")}


def _read(tmp_path: Path, tess, *, limits: OcrLimits = DEFAULT_LIMITS, number: int = 1):
    return tesseract.read_page(tmp_path / "page.png", number, ("ara", "fra"), tmp_path, limits,
                               time.monotonic() + 30, _tools(tess))


def test_minus_one_rows_are_ignored():
    tsv = _tsv(_row(1, -1, ""), _row(4, -1, ""), _row(5, -1, "ghost"), _row(5, 91.5, "bonjour"),
               _row(5, 80, "monde"))
    words = tesseract.parse_tsv(tsv)
    assert [w.text for w in words] == ["bonjour", "monde"]
    assert [w.confidence for w in words] == [91.5, 80.0]


def test_confidence_is_character_weighted():
    words = [tesseract.Word("ab", 100.0), tesseract.Word("cdefgh", 50.0)]
    assert tesseract.page_confidence(words) == 62.5  # (2*100 + 6*50) / 8
    assert tesseract.page_confidence([tesseract.Word(" ab ", 100.0), tesseract.Word("c", 40.0)]) == 80.0


def test_no_word_gives_zero_and_empty(tmp_path):
    assert tesseract.page_confidence([]) == 0.0
    assert tesseract.page_confidence([tesseract.Word("  ", 90.0)]) == 0.0
    page = _read(tmp_path, fake_tools.fake_tesseract("", _tsv(_row(1, -1, ""), _row(5, -1, ""))))
    assert page.empty is True
    assert page.confidence == 0.0
    assert page.needs_review is True
    assert page.word_count == 0
    assert page.script == "none"


def test_low_confidence_boundary():
    assert tesseract.needs_review(60.0, False) is False
    assert tesseract.needs_review(59.9, False) is True
    assert tesseract.needs_review(100.0, True) is True
    assert tesseract.needs_review(0.0, True) is True


def test_script_share_boundaries():
    def mix(arabic: int, latin: int) -> str:
        return "ب" * arabic + "a" * latin

    assert tesseract.script_of(mix(2, 8)) == "latin"
    assert tesseract.script_of(mix(8, 2)) == "arabic"
    assert tesseract.script_of(mix(3, 7)) == "mixed"
    assert tesseract.script_of(mix(7, 3)) == "mixed"
    assert tesseract.script_of("1234 56 7.8 !?") == "none"
    assert tesseract.script_of("") == "none"
    assert tesseract.script_of(mix(1, 4)) == "latin"  # exactly 4/5 Latin
    assert tesseract.script_of(mix(4, 1)) == "arabic"  # exactly 4/5 Arabic
    assert tesseract.script_of(mix(1, 3)) == "mixed"
    # digits and punctuation do not count as letters; Arabic-Indic digits are not letters either
    assert tesseract.script_of("ب١٢٣ 123 ...") == "arabic"
    # presentation forms count as Arabic script
    assert tesseract.script_of("ﺍﺎ") == "arabic"


@pytest.mark.parametrize("tsv", [
    "",
    "level\tpage_num\n",
    HEADER.replace("conf", "score") + "\n",
    _tsv(_row(5, "high", "mot")),
    _tsv(_row(5, "nan", "mot")),
    _tsv(_row(5, 101, "mot")),
    _tsv(_row(5, -2, "mot")),
    _tsv("5\t1\t1\t1"),
    _tsv(_row("x", 90, "mot")),
    _tsv("\t".join(["5"] * 11)),
])
def test_unreadable_tsv_is_an_engine_failure(tsv):
    with pytest.raises(OcrEngineFailed) as info:
        tesseract.parse_tsv(tsv)
    assert info.value.reason == "unreadable_output"
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_document_confidence_weighting():
    pages = [_page(1, "abcd", 90.0), _page(2, "ab", 60.0), _page(3, "", 0.0)]
    assert tesseract.document_confidence(pages) == 80.0  # (4*90 + 2*60) / 6
    assert tesseract.document_confidence([_page(1, "", 0.0), _page(2, "  ", 0.0)]) == 0.0
    assert tesseract.document_confidence([_page(1, "abc", 55.5)]) == 55.5


def test_page_text_is_cut_at_the_limit(tmp_path):
    tess = fake_tools.fake_tesseract("abcdefghij\n\n\f", _tsv(_row(5, 90, "abcdefghij")))
    limits = replace(DEFAULT_LIMITS, max_page_chars=4)
    page = _read(tmp_path, tess, limits=limits)
    assert page.text == "abcd"
    assert page.truncated is True
    exact = _read(tmp_path, tess, limits=replace(DEFAULT_LIMITS, max_page_chars=10))
    assert exact.text == "abcdefghij"  # trailing blank lines and form feed stripped
    assert exact.truncated is False
    assert exact.word_count == 1 and exact.confidence == 90.0 and exact.script == "latin"
    assert exact.needs_review is False


def test_tool_failure_and_missing_output(tmp_path):
    failing = fake_tools.fake_tesseract("x", _tsv(_row(5, 90, "x")), exit_code=3)
    with pytest.raises(OcrEngineFailed) as failed:
        _read(tmp_path, failing, number=7)
    assert (failed.value.reason, failed.value.page) == ("tool_failed", 7)

    silent = fake_tools.fake_worker("import sys\nsys.exit(0)\n", directory=tmp_path / "bin")
    with pytest.raises(OcrEngineFailed) as missing:
        _read(tmp_path, lambda name: str(silent) if name == "tesseract" else None, number=2)
    assert (missing.value.reason, missing.value.page) == ("unreadable_output", 2)

    bad_tsv = fake_tools.fake_tesseract("x", "not a tsv\n")
    with pytest.raises(OcrEngineFailed) as unreadable:
        _read(tmp_path, bad_tsv, number=4)
    assert (unreadable.value.reason, unreadable.value.page) == ("unreadable_output", 4)


def test_oversized_tool_output_is_unreadable(tmp_path):
    tess = fake_tools.fake_tesseract("a" * 100, _tsv(_row(5, 90, "a" * 100)))
    limits = replace(DEFAULT_LIMITS, tool_output_bytes=64)
    with pytest.raises(OcrEngineFailed) as info:
        _read(tmp_path, tess, limits=limits)
    assert info.value.reason == "unreadable_output"


def test_page_read_passes_the_documented_arguments(tmp_path):
    record = tmp_path / "record.jsonl"
    tess = fake_tools.fake_tesseract("mot", _tsv(_row(5, 90, "mot")), record=record)
    _read(tmp_path, tess, number=3)
    argv = __import__("json").loads(record.read_text().splitlines()[-1])["argv"]
    assert argv[1:] == ["page.png", "out-0003", "-l", "ara+fra", "--dpi", "300", "--psm", str(tesseract.TESSERACT_PSM), "txt", "tsv"]


def test_probe_parses_version_and_languages(tmp_path):
    tess = fake_tools.fake_tesseract("", "", version="tesseract 5.3.0", langs=("ara", "fra", "osd"))
    info = tesseract.probe(_tools(tess), tmp_path, timeout_s=5, output_cap=4096)
    assert info.version == "tesseract 5.3.0"
    assert info.languages == ("ara", "fra", "osd")


def test_probe_output_is_capped(tmp_path):
    tess = fake_tools.fake_tesseract("", "", langs=tuple(f"lang{i:03d}" for i in range(200)))
    with pytest.raises(OcrEngineFailed) as info:
        tesseract.probe(_tools(tess), tmp_path, timeout_s=5, output_cap=256)
    assert info.value.reason == "unreadable_output"


def test_missing_language_is_unavailable(tmp_path):
    tess = fake_tools.fake_tesseract("", "", langs=("fra", "eng"))
    info = tesseract.probe(_tools(tess), tmp_path, timeout_s=5, output_cap=4096)
    tesseract.ensure_languages(info, ("fra",))
    with pytest.raises(OcrEngineUnavailable) as missing:
        tesseract.ensure_languages(info, ("ara", "fra"))
    assert missing.value.reason == "language_data_missing"
    with pytest.raises(OcrEngineUnavailable) as no_tool:
        tesseract.probe({"tesseract": None}, tmp_path, timeout_s=5, output_cap=4096)
    assert no_tool.value.reason == "tool_missing"


def _geo(block: int, par: int, line: int, left: int, top: int, width: int, height: int,
         conf: float = 95, text: str = "mot") -> str:
    return "\t".join(["5", "1", str(block), str(par), str(line), "1", str(left), str(top), str(width),
                       str(height), str(conf), text])


def test_split_line_marks_page_for_review(tmp_path):
    rows = [_geo(1, 1, 1, 1500, 100, 400, 40), _geo(1, 1, 2, 800, 102, 400, 40), _geo(1, 1, 3, 100, 98, 400, 40)]
    words = tesseract.parse_tsv(_tsv(*rows))
    assert tesseract.has_split_line(words) is True
    page = _read(tmp_path, fake_tools.fake_tesseract("mot mot mot", _tsv(*rows)))
    assert page.confidence == 95.0
    assert page.needs_review is True
    assert tesseract.needs_review(95.0, False, True) is True
    assert tesseract.needs_review(95.0, False) is False


def test_stacked_lines_are_not_split():
    rows = [_geo(1, 1, n, 100, 100 + 60 * n, 900, 40) for n in range(1, 11)]
    assert tesseract.has_split_line(tesseract.parse_tsv(_tsv(*rows))) is False
    one_line_many_words = [_geo(1, 1, 1, 100 + 120 * n, 100, 100, 40) for n in range(8)]
    assert tesseract.has_split_line(tesseract.parse_tsv(_tsv(*one_line_many_words))) is False
    assert tesseract.has_split_line([]) is False


def test_split_boundary_is_half_the_smaller_height():
    # heights 40 and 100: smaller 40, half is 20. Second group top 120 -> overlap with [100,140] is 20.
    def split(second_top: int) -> bool:
        rows = [_geo(1, 1, 1, 100, 100, 300, 40), _geo(1, 1, 2, 600, second_top, 300, 100)]
        return tesseract.has_split_line(tesseract.parse_tsv(_tsv(*rows)))

    assert split(120) is True  # overlap exactly 20 = half of 40
    assert split(121) is False  # one pixel less
    # touching horizontal ranges do not overlap
    rows = [_geo(1, 1, 1, 100, 100, 300, 40), _geo(1, 1, 2, 400, 100, 300, 40)]
    assert tesseract.has_split_line(tesseract.parse_tsv(_tsv(*rows))) is True
    rows = [_geo(1, 1, 1, 100, 100, 300, 40), _geo(1, 1, 2, 399, 100, 300, 40)]
    assert tesseract.has_split_line(tesseract.parse_tsv(_tsv(*rows))) is False


def test_side_by_side_without_vertical_overlap_is_not_split():
    rows = [_geo(1, 1, 1, 100, 100, 300, 40), _geo(1, 1, 2, 500, 140, 300, 40)]  # second starts where first ends
    assert tesseract.has_split_line(tesseract.parse_tsv(_tsv(*rows))) is False
    rows = [_geo(1, 1, 1, 100, 100, 300, 40), _geo(1, 1, 2, 500, 200, 300, 40)]
    assert tesseract.has_split_line(tesseract.parse_tsv(_tsv(*rows))) is False


def test_document_needs_review_if_any_page_does():
    good = _page(1, "abcd", 90.0)
    flagged = WorkerPage(number=2, text="abcd", confidence=90.0, word_count=1, script="latin", empty=False,
                         truncated=False, needs_review=True)
    assert tesseract.document_confidence([good, flagged]) == 90.0
    assert tesseract.document_needs_review([good, flagged]) is True
    assert tesseract.document_needs_review([good, good]) is False


def test_document_needs_review_below_low_confidence():
    assert tesseract.document_needs_review([_page(1, "abcd", 60.0)]) is False
    assert tesseract.document_needs_review([_page(1, "abcd", 59.9)]) is True


@pytest.mark.parametrize("column", [2, 3, 4, 6, 7, 8, 9])
def test_non_integer_geometry_is_unreadable(column):
    fields = ["5", "1", "1", "1", "1", "1", "0", "0", "10", "10", "90", "mot"]
    fields[column] = "1.5"
    with pytest.raises(OcrEngineFailed) as info:
        tesseract.parse_tsv(_tsv("\t".join(fields)))
    assert info.value.reason == "unreadable_output"
