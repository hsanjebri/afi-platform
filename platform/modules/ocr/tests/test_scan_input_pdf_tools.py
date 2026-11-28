"""Page preparation with real Poppler (pdfinfo, pdftoppm): needs the system packages, skips without them."""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import Image

from modules.ocr import scan_input
from modules.ocr.contract import OcrLimits, ScanRejected
from modules.ocr.runner import resolve_tools
from modules.ocr.tests import synthetic


@pytest.fixture(autouse=True)
def _poppler():
    synthetic.require_system(tools=("pdfinfo", "pdftoppm"))


def _prepare(tmp_path: Path, content: bytes, limits: OcrLimits) -> list[Path]:
    (tmp_path / "in.bin").write_bytes(content)
    return scan_input.prepare_pages(
        tmp_path / "in.bin", "pdf", tmp_path, limits, time.monotonic() + 120, resolve_tools()
    )


def _pages(count: int) -> list[Image.Image]:
    """Pages told apart by their width, so the order can be checked after rendering."""
    return [synthetic.blank_page((200 + 40 * i, 300)) for i in range(count)]


def test_real_pdf_pages_render_in_order(tmp_path):
    # 12 pages: real Poppler zero-pads the page number by the document's digit count
    paths = _prepare(tmp_path, synthetic.as_pdf(_pages(12)), OcrLimits())
    assert [p.name for p in paths] == [f"page-{i:04d}.png" for i in range(1, 13)]
    ratios = []
    for p in paths:
        with Image.open(p) as page:
            assert page.format == "PNG" and page.mode == "L"
            assert max(page.size) == OcrLimits().pdf_scale_to
            ratios.append(page.width / page.height)
    assert ratios == sorted(ratios) and len(set(ratios)) == 12


def test_real_pdf_page_count_boundary(tmp_path):
    limits = OcrLimits(max_pages=3)
    ok = tmp_path / "ok"
    ok.mkdir()
    assert len(_prepare(ok, synthetic.as_pdf(_pages(3)), limits)) == 3
    over = tmp_path / "over"
    over.mkdir()
    with pytest.raises(ScanRejected) as info:
        _prepare(over, synthetic.as_pdf(_pages(4)), limits)
    assert info.value.reason == "too_many_pages"


def test_truncated_pdf_is_malformed(tmp_path):
    content = synthetic.as_pdf(_pages(3))
    with pytest.raises(ScanRejected) as info:
        _prepare(tmp_path, content[: len(content) // 3], OcrLimits())
    assert info.value.reason == "malformed"
    assert info.value.__cause__ is None and info.value.__context__ is None
