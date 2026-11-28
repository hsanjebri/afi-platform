"""Scan input checks (parent: `check_size`, `sniff`) and page preparation (worker: `prepare_pages`).

`check_size` and `sniff` are pure and Pillow-free: the parent imports them. Pillow is imported inside
`prepare_pages` only, so the platform process never loads it. Errors are raised outside any `except`
block (a failure is recorded inside it) so none carries a chain, and they hold codes and page numbers only.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from modules.ocr.contract import (
    OcrEngineUnavailable,
    OcrError,
    OcrLimits,
    OcrTimeout,
    ScanFormat,
    ScanRejected,
)
from modules.ocr.runner import ToolName, read_capped, run_tool

_PDF_STEM = "pdf-{:04d}"
_PAGES_LINE = re.compile(r"^Pages:[ \t]+([0-9]+)[ \t]*$", re.MULTILINE)
_PIL_NAMES = {"png": "PNG", "jpeg": "JPEG", "tiff": "TIFF"}
_Failure = tuple[str, int | None]


def check_size(n: int, limits: OcrLimits) -> None:
    if n == 0:
        raise ScanRejected("empty")
    if n > limits.max_bytes:
        raise ScanRejected("too_large")


def sniff(content: bytes) -> ScanFormat:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if content.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if content.startswith(b"%PDF-"):
        return "pdf"
    raise ScanRejected("unsupported_format")


def _page_path(workdir: Path, number: int) -> Path:
    return workdir / f"page-{number:04d}.png"


def _check_dimensions(width: int, height: int, limits: OcrLimits) -> str | None:
    if max(width, height) > limits.max_side_px or width * height > limits.max_page_pixels:
        return "image_too_large"
    if min(width, height) < limits.min_side_px:
        return "image_too_small"
    return None


def _convert_frames(
    src: Path, fmt: ScanFormat, workdir: Path, first_number: int, limits: OcrLimits, deadline: float,
    state: list[int],
) -> tuple[list[Path], _Failure | None]:
    from PIL import Image, ImageOps

    out: list[Path] = []
    with Image.open(src, formats=[_PIL_NAMES[fmt]]) as image:
        frames = 0
        for index in range(limits.max_pages + 1):
            try:
                image.seek(index)
            except EOFError:
                break
            frames += 1
        if frames > 1 and fmt != "tiff":
            return out, ("unsupported_format", None)
        if frames > limits.max_pages:
            return out, ("too_many_pages", None)
        for index in range(frames):
            number = first_number + index
            state[0] = number
            if time.monotonic() >= deadline:
                return out, ("deadline", number)
            image.seek(index)
            problem = _check_dimensions(image.width, image.height, limits)
            if problem:
                return out, (problem, number)
            image.load()
            frame = ImageOps.exif_transpose(image) if fmt == "jpeg" else image
            target = _page_path(workdir, number)
            frame.convert("L").save(target, format="PNG")
            out.append(target)
    return out, None


def _convert(
    src: Path, fmt: ScanFormat, workdir: Path, first_number: int, limits: OcrLimits, deadline: float
) -> list[Path]:
    from PIL import Image

    state = [first_number]
    paths: list[Path] = []
    failure: _Failure | None = None
    try:
        paths, failure = _convert_frames(src, fmt, workdir, first_number, limits, deadline, state)
    except OcrError:
        raise
    except Image.DecompressionBombError:
        failure = ("image_too_large", state[0])
    except Exception:
        failure = ("malformed", state[0])
    if failure is not None:
        if failure[0] == "deadline":
            raise OcrTimeout("deadline", failure[1])
        raise ScanRejected(failure[0], failure[1])  # type: ignore[arg-type]
    return paths


def _rendered(workdir: Path, number: int) -> Path | None:
    """The file pdftoppm wrote for page `number`: the bare prefix (`-singlefile`), or the prefix followed by
    the page number with or without zero padding (Poppler pads by the document's digit count)."""
    stem = _PDF_STEM.format(number)
    names = [f"{stem}.png", f"{stem}-{number}.png"]
    names += [f"{stem}-{number:0{width}d}.png" for width in range(2, 8)]
    return next((workdir / n for n in names if (workdir / n).is_file()), None)


def _pdf_page_count(in_path: Path, workdir: Path, limits: OcrLimits, deadline: float, tool: str) -> int:
    out = workdir / "pdfinfo.txt"
    code = run_tool(
        tool,
        [in_path.name if in_path.parent == workdir else str(in_path)],
        cwd=workdir,
        timeout_s=min(limits.pdfinfo_timeout_s, deadline - time.monotonic()),
        step="pdfinfo",
        stdout_path=out,
    )
    text: str | None = None
    if code == 0:
        try:
            text = read_capped(out, limits.tool_output_bytes).decode("utf-8", errors="replace")
        except FileNotFoundError:
            text = None
    match = _PAGES_LINE.search(text) if text is not None else None
    if match is None:
        raise ScanRejected("malformed")
    pages = int(match.group(1))
    if pages == 0:
        raise ScanRejected("empty")
    if pages > limits.max_pages:
        raise ScanRejected("too_many_pages")
    return pages


def prepare_pages(
    in_path: Path,
    fmt: ScanFormat,
    workdir: Path,
    limits: OcrLimits,
    deadline: float,
    tools: dict[ToolName, str | None],
) -> list[Path]:
    """Grayscale PNG pages `workdir/page-0001.png`, ... in order. `deadline` is a `time.monotonic()` instant."""
    if fmt != "pdf":
        return _convert(in_path, fmt, workdir, 1, limits, deadline)
    pdfinfo, pdftoppm = tools.get("pdfinfo"), tools.get("pdftoppm")
    if not pdfinfo or not pdftoppm:
        raise OcrEngineUnavailable("tool_missing")
    pages = _pdf_page_count(in_path, workdir, limits, deadline, pdfinfo)
    source = in_path.name if in_path.parent == workdir else str(in_path)
    result: list[Path] = []
    for number in range(1, pages + 1):
        code = run_tool(
            pdftoppm,
            ["-f", str(number), "-l", str(number), "-scale-to", str(limits.pdf_scale_to), "-gray", "-png",
             "-singlefile", source, _PDF_STEM.format(number)],
            cwd=workdir,
            timeout_s=min(limits.pdftoppm_timeout_s, deadline - time.monotonic()),
            step="pdftoppm",
            page=number,
        )
        rendered = _rendered(workdir, number) if code == 0 else None
        if rendered is None:
            raise ScanRejected("malformed", number)
        result.extend(_convert(rendered, "png", workdir, number, limits, deadline))
        rendered.unlink()
    return result
