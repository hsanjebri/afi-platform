"""Container tests: real Tesseract (ara, fra), Pillow raqm and the fonts. Skipped where they are missing.

Page segmentation mode, measured in the branch image (Tesseract 5.3.0, `-l ara+fra --dpi 300`, full document
pages of the fictitious paragraph repeated 12 times, 2480 x 3508, 48 px, seed 0, no degradation).
Bounds: Arabic CER <= 0.20, French CER <= 0.05. `TESSERACT_PSM` is the lowest mode meeting both.

| mode | Arabic CER | French CER |
| ---- | ---------- | ---------- |
| 3    | 0.4212     | 0.0000     |
| 4    | 0.0768     | 0.0000     |
| 6    | 0.0768     | 0.0000     |

Mode 3 misses the Arabic bound; 4 is the lowest that meets both. Mode 7 reads one line only and is excluded.
"""
import re
import time
from dataclasses import replace
from pathlib import Path

from modules.ocr import tesseract
from modules.ocr.contract import DEFAULT_LIMITS
from modules.ocr.runner import resolve_tools
from modules.ocr.tests import synthetic

FRENCH_CER_BOUND = 0.05
ARABIC_CER_BOUND = 0.20


def _need() -> None:
    synthetic.require_system(tools=("tesseract",), languages=("ara", "fra"), raqm=True, fonts=True)


def _levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _cer(expected: str, got: str) -> float:
    expected, got = _normalise(expected), _normalise(got)
    return _levenshtein(expected, got) / len(expected)


def _read(tmp_path: Path, page, languages=("ara", "fra"), number: int = 1):
    png = tmp_path / "page.png"
    page.save(png)
    return tesseract.read_page(png, number, languages, tmp_path, DEFAULT_LIMITS, time.monotonic() + 120,
                               resolve_tools())


def _document(text: str) -> str:
    return " ".join([text] * 12)


def test_french_document_page_reads_back(tmp_path):
    _need()
    expected = _document(synthetic.FICTITIOUS_FR)
    page = _read(tmp_path, synthetic.render_page(expected, "fra"))
    cer = _cer(expected, page.text)
    print(f"french document CER = {cer:.4f}")
    assert cer <= FRENCH_CER_BOUND, f"measured CER {cer:.4f}"
    assert page.script == "latin"
    assert page.needs_review is False


def test_arabic_document_page_reads_back(tmp_path):
    _need()
    expected = _document(synthetic.FICTITIOUS_AR)
    page = _read(tmp_path, synthetic.render_page(expected, "ara"))
    cer = _cer(expected, page.text)
    print(f"arabic document CER = {cer:.4f}")
    assert cer <= ARABIC_CER_BOUND, f"measured CER {cer:.4f}"
    assert page.script == "arabic"


def test_single_short_line_page_is_flagged_for_review(tmp_path):
    _need()
    page = _read(tmp_path, synthetic.render_page(synthetic.FICTITIOUS_AR, "ara"))
    cer = _cer(synthetic.FICTITIOUS_AR, page.text)
    tsv = (tmp_path / "out-0001.tsv").read_text(encoding="utf-8")
    split = tesseract.has_split_line(tesseract.parse_tsv(tsv))
    message = f"CER {cer:.4f}, confidence {page.confidence}, split {split}, needs_review {page.needs_review}"
    print(message)
    if cer > ARABIC_CER_BOUND:
        assert page.needs_review is True, message
    assert page.needs_review == (split or page.confidence < 60.0), message


def test_degradation_lowers_confidence(tmp_path):
    _need()
    size = (1240, 600)  # small page: a heavily degraded full page makes Tesseract slow
    clean = _read(tmp_path, synthetic.render_page(synthetic.FICTITIOUS_FR, "fra", size=size, font_px=32))
    degraded = _read(tmp_path, synthetic.render_page(synthetic.FICTITIOUS_FR, "fra", size=size, font_px=32,
                                                     blur=2.5, noise=60.0, rotate_deg=3.0, seed=3))
    print(f"confidence clean = {clean.confidence}, degraded = {degraded.confidence}")
    assert degraded.confidence < clean.confidence


def test_blank_page_is_empty_and_needs_review(tmp_path):
    _need()
    page = _read(tmp_path, synthetic.blank_page((1240, 1754)))
    assert page.empty is True
    assert page.confidence == 0.0
    assert page.needs_review is True
    assert page.script == "none"


def test_mixed_page_reports_mixed_script(tmp_path):
    _need()
    arabic = synthetic.render_page(synthetic.FICTITIOUS_AR, "ara", size=(2480, 600))
    french = synthetic.render_page(synthetic.FICTITIOUS_FR, "fra", size=(2480, 600))
    both = synthetic.blank_page((2480, 1200))
    both.paste(arabic, (0, 0))
    both.paste(french, (0, 600))
    page = _read(tmp_path, both)
    print(f"mixed script = {page.script}")
    assert page.script == "mixed"


def test_languages_requested_are_used(tmp_path):
    _need()
    arabic_page = synthetic.render_page(synthetic.FICTITIOUS_AR, "ara")
    with_ara = _read(tmp_path, arabic_page, ("ara",))
    only_fra = _read(tmp_path, arabic_page, ("fra",))
    print(f"arabic page: ara CER = {_cer(synthetic.FICTITIOUS_AR, with_ara.text):.4f}, "
          f"fra CER = {_cer(synthetic.FICTITIOUS_AR, only_fra.text):.4f}")
    assert with_ara.script == "arabic"
    assert only_fra.script != "arabic"  # without the Arabic pack the page cannot be read as Arabic letters


def test_probe_lists_ara_and_fra(tmp_path):
    _need()
    info = tesseract.probe(resolve_tools(), tmp_path, timeout_s=DEFAULT_LIMITS.probe_timeout_s,
                           output_cap=DEFAULT_LIMITS.tool_output_bytes)
    assert "ara" in info.languages and "fra" in info.languages
    assert info.version.lower().startswith("tesseract")
    tesseract.ensure_languages(info, ("ara", "fra"))
