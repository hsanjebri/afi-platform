"""Scan input checks and page preparation: in-process, Poppler replaced by fakes, no system package."""
from __future__ import annotations

import io
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest
from PIL import Image, ImageFile
from PIL.PngImagePlugin import PngImageFile

from modules.ocr import scan_input
from modules.ocr.contract import OcrEngineFailed, OcrEngineUnavailable, OcrLimits, OcrTimeout, ScanRejected
from modules.ocr.tests import fake_tools, synthetic

PLATFORM_DIR = Path(__file__).resolve().parents[3]
LIMITS = OcrLimits()


class LoadCalled(BaseException):
    """Not an Exception: the code under test cannot swallow it as a decode failure."""


def _deadline(seconds: float = 60.0) -> float:
    return time.monotonic() + seconds


def _prepare(tmp_path: Path, content: bytes, fmt: str, limits: OcrLimits = LIMITS, tools: dict | None = None):
    (tmp_path / "in.bin").write_bytes(content)
    return scan_input.prepare_pages(
        tmp_path / "in.bin", fmt, tmp_path, limits, _deadline(), tools or {}
    )


def _rejected(tmp_path: Path, content: bytes, fmt: str, limits: OcrLimits = LIMITS) -> ScanRejected:
    with pytest.raises(ScanRejected) as info:
        _prepare(tmp_path, content, fmt, limits)
    return info.value


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _png_declaring(width: int, height: int) -> bytes:
    """A PNG header declaring a size with a tiny body: nothing real behind the declaration."""
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(b"\x00")) + _chunk(b"IEND", b""))


def _png(size: tuple[int, int]) -> bytes:
    return synthetic.as_png(synthetic.blank_page(size))


def test_size_boundaries():
    limits = OcrLimits(max_bytes=100)
    with pytest.raises(ScanRejected) as empty:
        scan_input.check_size(0, limits)
    assert empty.value.reason == "empty"
    scan_input.check_size(1, limits)
    scan_input.check_size(100, limits)
    with pytest.raises(ScanRejected) as big:
        scan_input.check_size(101, limits)
    assert big.value.reason == "too_large"


@pytest.mark.parametrize("content,expected", [
    (b"\x89PNG\r\n\x1a\n" + b"rest", "png"),
    (b"\xff\xd8\xff\xe0rest", "jpeg"),
    (b"II*\x00rest", "tiff"),
    (b"MM\x00*rest", "tiff"),
    (b"%PDF-1.7\nrest", "pdf"),
])
def test_sniff_accepts_the_four_formats_and_refuses_others(content, expected):
    assert scan_input.sniff(content) == expected


@pytest.mark.parametrize("content", [
    b"GIF89a....", b"BM......", b"RIFF\x00\x00\x00\x00WEBPVP8 ", b"PK\x03\x04rest", b"plain text, fictitious",
    b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", b"\x89PNG\r\n\x1a", b"",
])
def test_sniff_refuses_other_content(content):
    with pytest.raises(ScanRejected) as info:
        scan_input.sniff(content)
    assert info.value.reason == "unsupported_format"


def test_check_size_and_sniff_do_not_import_pil():
    code = (
        f"import sys; sys.path.insert(0, {str(PLATFORM_DIR)!r}); "
        "from modules.ocr.scan_input import check_size, sniff; "
        "assert 'PIL' not in sys.modules, 'PIL imported'"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


def test_declared_dimensions_checked_before_decode(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise LoadCalled()

    for target in (Image.Image, ImageFile.ImageFile, PngImageFile):
        monkeypatch.setattr(target, "load", boom)
    # absurd declaration: refused as too large, never decoded
    assert _rejected(tmp_path, _png_declaring(100_000, 100_000), "png").reason == "image_too_large"
    limits = OcrLimits(min_side_px=32, max_side_px=100, max_page_pixels=5000)
    cases = [
        ((101, 40), "image_too_large"),  # max_side_px + 1
        ((100, 51), "image_too_large"),  # pixels 5100 > 5000
        ((31, 50), "image_too_small"),  # min_side_px - 1
        ((50, 31), "image_too_small"),
    ]
    for size, reason in cases:
        error = _rejected(tmp_path, _png_declaring(*size), "png", limits)
        assert (error.reason, error.page) == (reason, 1), size
    # accepted sizes reach the decode step (the patched load fires): at the boundaries nothing is refused
    for size in [(100, 50), (32, 32), (32, 100)]:
        (tmp_path / "in.bin").write_bytes(_png_declaring(*size))
        with pytest.raises(LoadCalled):
            scan_input.prepare_pages(tmp_path / "in.bin", "png", tmp_path, limits, _deadline(), {})


def test_dimension_boundaries_on_real_images(tmp_path):
    limits = OcrLimits(min_side_px=32, max_side_px=100, max_page_pixels=5000)
    for size in [(100, 50), (32, 32), (32, 100)]:
        assert len(_prepare(tmp_path, _png(size), "png", limits)) == 1
    assert _rejected(tmp_path, _png((101, 40)), "png", limits).reason == "image_too_large"
    assert _rejected(tmp_path, _png((100, 51)), "png", limits).reason == "image_too_large"
    assert _rejected(tmp_path, _png((31, 50)), "png", limits).reason == "image_too_small"


def test_one_by_one_image_is_too_small(tmp_path):
    assert _rejected(tmp_path, _png((1, 1)), "png").reason == "image_too_small"


def test_tiff_page_count_boundaries(tmp_path):
    limits = OcrLimits(max_pages=3)
    page = synthetic.blank_page((64, 64))
    paths = _prepare(tmp_path, synthetic.as_tiff([page] * 3), "tiff", limits)
    assert [p.name for p in paths] == ["page-0001.png", "page-0002.png", "page-0003.png"]
    assert _rejected(tmp_path, synthetic.as_tiff([page] * 4), "tiff", limits).reason == "too_many_pages"


def test_tiff_frame_too_small_reports_its_page(tmp_path):
    big, small = synthetic.blank_page((64, 64)), synthetic.blank_page((8, 64))
    error = _rejected(tmp_path, synthetic.as_tiff([big, small]), "tiff")
    assert (error.reason, error.page) == ("image_too_small", 2)


def _pdfinfo_script(directory: Path, body: str) -> dict:
    return {"pdfinfo": str(fake_tools.fake_worker(body, directory=directory)), "pdftoppm": "/nonexistent/pdftoppm"}


def _fake_pdf_tools(tmp_path: Path, pages: int, **kw) -> dict:
    png = _png((64, 64))
    tools = fake_tools.combine(
        fake_tools.fake_pdfinfo(pages, directory=tmp_path / "bin-a", **kw),
        fake_tools.fake_pdftoppm(png, directory=tmp_path / "bin-b"),
    )
    return {"pdfinfo": tools("pdfinfo"), "pdftoppm": tools("pdftoppm")}


def test_pdf_page_count_from_pdfinfo(tmp_path):
    limits = OcrLimits(max_pages=3)
    work = tmp_path / "w"
    work.mkdir()
    pdf = b"%PDF-1.7 fictitious"

    def run(tools, lim=limits):
        return _prepare(work, pdf, "pdf", lim, tools)

    with pytest.raises(ScanRejected) as zero:
        run(_fake_pdf_tools(tmp_path, 0))
    assert zero.value.reason == "empty"
    assert len(run(_fake_pdf_tools(tmp_path, 3))) == 3
    with pytest.raises(ScanRejected) as over:
        run(_fake_pdf_tools(tmp_path, 4))
    assert over.value.reason == "too_many_pages"
    with pytest.raises(ScanRejected) as nopages:
        run(_pdfinfo_script(tmp_path / "bin-c", "print('Title: fictitious')\n"))
    assert nopages.value.reason == "malformed"
    with pytest.raises(ScanRejected) as notnumber:
        run(_pdfinfo_script(tmp_path / "bin-d", "print('Pages:          many')\n"))
    assert notnumber.value.reason == "malformed"
    with pytest.raises(ScanRejected) as failed:
        run(_fake_pdf_tools(tmp_path, 2, exit_code=1))
    assert failed.value.reason == "malformed"
    # output above tool_output_bytes ("Pages:          3\n" is 18 bytes)
    cap = OcrLimits(max_pages=3, tool_output_bytes=17)
    with pytest.raises(OcrEngineFailed) as huge:
        run(_fake_pdf_tools(tmp_path, 3), cap)
    assert huge.value.reason == "unreadable_output"
    cap_ok = OcrLimits(max_pages=3, tool_output_bytes=18)
    assert len(run(_fake_pdf_tools(tmp_path, 3), cap_ok)) == 3


def test_pdf_missing_poppler_is_engine_unavailable(tmp_path):
    with pytest.raises(OcrEngineUnavailable) as info:
        _prepare(tmp_path, b"%PDF-1.7", "pdf", LIMITS, {"pdfinfo": None, "pdftoppm": None})
    assert info.value.reason == "tool_missing"


def test_pdf_pages_are_found_with_or_without_zero_padding(tmp_path):
    padded = fake_tools.fake_worker(
        "import sys\n"
        "a = sys.argv[1:]\n"
        "n = int(a[a.index('-f') + 1])\n"
        f"open(a[-1] + '-%02d.png' % n, 'wb').write({_png((64, 64))!r})\n",
        directory=tmp_path / "bin-p",
    )
    tools = {"pdfinfo": fake_tools.fake_pdfinfo(12, directory=tmp_path / "bin-i")("pdfinfo"), "pdftoppm": str(padded)}
    work = tmp_path / "w"
    work.mkdir()
    paths = _prepare(work, b"%PDF-1.7", "pdf", LIMITS, tools)
    assert [p.name for p in paths] == [f"page-{i:04d}.png" for i in range(1, 13)]
    # the unpadded form (fake pdftoppm) is accepted too
    plain = _fake_pdf_tools(tmp_path, 12)
    work2 = tmp_path / "w2"
    work2.mkdir()
    assert len(_prepare(work2, b"%PDF-1.7", "pdf", LIMITS, plain)) == 12


def test_pdf_page_without_output_is_malformed(tmp_path):
    nothing = fake_tools.fake_worker("pass\n", directory=tmp_path / "bin-n")
    tools = {"pdfinfo": fake_tools.fake_pdfinfo(2, directory=tmp_path / "bin-i")("pdfinfo"), "pdftoppm": str(nothing)}
    work = tmp_path / "w"
    work.mkdir()
    with pytest.raises(ScanRejected) as info:
        _prepare(work, b"%PDF-1.7", "pdf", LIMITS, tools)
    assert (info.value.reason, info.value.page) == ("malformed", 1)
    failing = fake_tools.fake_worker("import sys; sys.exit(1)\n", directory=tmp_path / "bin-f")
    tools["pdftoppm"] = str(failing)
    with pytest.raises(ScanRejected) as failed:
        _prepare(work, b"%PDF-1.7", "pdf", LIMITS, tools)
    assert failed.value.reason == "malformed"


def test_pdf_tool_timeout_is_reported(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    slow_info = _fake_pdf_tools(tmp_path, 2, sleep_s=30)
    with pytest.raises(OcrTimeout) as info:
        _prepare(work, b"%PDF-1.7", "pdf", OcrLimits(pdfinfo_timeout_s=0.3), slow_info)
    assert info.value.step == "pdfinfo"
    slow_render = {
        "pdfinfo": fake_tools.fake_pdfinfo(2, directory=tmp_path / "bin-i")("pdfinfo"),
        "pdftoppm": fake_tools.fake_pdftoppm(_png((64, 64)), sleep_s=30, directory=tmp_path / "bin-s")("pdftoppm"),
    }
    with pytest.raises(OcrTimeout) as render:
        _prepare(work, b"%PDF-1.7", "pdf", OcrLimits(pdftoppm_timeout_s=0.3), slow_render)
    assert (render.value.step, render.value.page) == ("pdftoppm", 1)


def test_deadline_already_passed_is_reported(tmp_path):
    (tmp_path / "in.bin").write_bytes(_png((64, 64)))
    with pytest.raises(OcrTimeout) as info:
        scan_input.prepare_pages(tmp_path / "in.bin", "png", tmp_path, LIMITS, time.monotonic() - 1, {})
    assert info.value.step == "deadline"


def test_truncated_and_corrupt_images_are_malformed(tmp_path):
    page = synthetic.pattern_page((200, 200))
    cases = {
        "png": [synthetic.as_png(page)[:300], b"\x89PNG\r\n\x1a\n" + b"garbage" * 20],
        "jpeg": [synthetic.as_jpeg(page)[: len(synthetic.as_jpeg(page)) // 2], b"\xff\xd8\xff" + b"garbage" * 20],
        "tiff": [synthetic.as_tiff([page])[:200], b"II*\x00" + b"garbage" * 20],
    }
    for fmt, contents in cases.items():
        for content in contents:
            error = _rejected(tmp_path, content, fmt)
            assert error.reason == "malformed", (fmt, len(content))
            assert error.__cause__ is None and error.__context__ is None


def test_declared_format_must_match_the_content(tmp_path):
    assert _rejected(tmp_path, synthetic.as_png(synthetic.blank_page((64, 64))), "jpeg").reason == "malformed"


def test_animated_png_is_refused(tmp_path):
    frames = [synthetic.blank_page((64, 64)), synthetic.pattern_page((64, 64))]
    out = io.BytesIO()
    frames[0].save(out, format="PNG", save_all=True, append_images=frames[1:])
    assert _rejected(tmp_path, out.getvalue(), "png").reason == "unsupported_format"


def test_pages_are_grayscale_pngs_written_in_the_workdir(tmp_path):
    rgb = Image.new("RGB", (64, 48), (200, 30, 30))
    out = io.BytesIO()
    rgb.save(out, format="PNG")
    paths = _prepare(tmp_path, out.getvalue(), "png")
    assert paths == [tmp_path / "page-0001.png"]
    with Image.open(paths[0]) as page:
        assert page.format == "PNG" and page.mode == "L" and page.size == (64, 48)
    for content, fmt in [(synthetic.as_jpeg(synthetic.pattern_page((64, 64))), "jpeg"),
                         (synthetic.as_tiff([synthetic.pattern_page((64, 64))] * 2), "tiff")]:
        work = tmp_path / fmt
        work.mkdir()
        got = _prepare(work, content, fmt)
        assert all(p.parent == work for p in got)
        for p in got:
            with Image.open(p) as page:
                assert page.format == "PNG" and page.mode == "L"


def test_pdf_pages_are_grayscale_pngs_in_order(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    paths = _prepare(work, b"%PDF-1.7", "pdf", LIMITS, _fake_pdf_tools(tmp_path, 3))
    assert [p.name for p in paths] == ["page-0001.png", "page-0002.png", "page-0003.png"]
    with Image.open(paths[2]) as page:
        assert page.mode == "L"
    assert not list(work.glob("pdf-*.png"))


def test_jpeg_exif_rotation_is_applied(tmp_path):
    exif = Image.Exif()
    exif[274] = 6  # rotate 90 degrees clockwise to display
    out = io.BytesIO()
    synthetic.blank_page((80, 40)).save(out, format="JPEG", exif=exif)
    paths = _prepare(tmp_path, out.getvalue(), "jpeg")
    with Image.open(paths[0]) as page:
        assert page.size == (40, 80)


def test_pillow_limits_are_left_alone():
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False
    source = Path(scan_input.__file__).read_text(encoding="utf-8")
    assert "MAX_IMAGE_PIXELS" not in source and "LOAD_TRUNCATED_IMAGES" not in source
