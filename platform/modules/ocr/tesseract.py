"""Tesseract side of the OCR worker: probe, page read, TSV parsing and the page measures. No Pillow, no logging.

Measures are internal rules (see the contract): confidence is the character-weighted mean of word
confidences, the script is decided by exact integer counts against `ARABIC_SCRIPT_SHARE`.
Errors are raised outside any `except` block (a flag is set inside it) so none carries a `__context__`.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from modules.ocr.contract import (
    ARABIC_SCRIPT_SHARE,
    LOW_CONFIDENCE,
    OcrEngineFailed,
    OcrEngineUnavailable,
    OcrLimits,
    Script,
)
from modules.ocr.protocol import WorkerPage
from modules.ocr.runner import read_capped, run_tool

TSV_COLUMNS = (
    "level", "page_num", "block_num", "par_num", "line_num", "word_num",
    "left", "top", "width", "height", "conf", "text",
)
_WORD_LEVEL = 5
# Page segmentation mode, chosen once by measurement on full document pages in the image (see
# tests/test_tesseract_engine_tools.py): mode 3 misses the Arabic bound, 4 meets both.
TESSERACT_PSM = 4
_LANGS_HEADER = "List of available languages"

_ARABIC_RANGES = (
    (0x0600, 0x06FF),
    (0x0750, 0x077F),
    (0x08A0, 0x08FF),
    (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFF),
)


@dataclass(frozen=True)
class Word:
    text: str
    confidence: float
    block: int = 0
    par: int = 0
    line: int = 0
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0


@dataclass(frozen=True)
class EngineInfo:
    version: str
    languages: tuple[str, ...]


def _decode(data: bytes | None) -> str | None:
    return None if data is None else data.decode("utf-8", errors="replace")


def _read_file(path: Path, cap: int) -> bytes | None:
    """The file's bytes (at most `cap`), None when it does not exist; oversize raises `unreadable_output`."""
    data: bytes | None = None
    try:
        data = read_capped(path, cap)
    except FileNotFoundError:
        data = None
    return data


def parse_tsv(tsv: str) -> list[Word]:
    """Word rows (level 5) with a confidence; rows with `-1` are dropped. Anything malformed is unreadable."""
    lines = tsv.split("\n")
    bad = lines[0].rstrip("\r").split("\t") != list(TSV_COLUMNS)
    words: list[Word] = []
    if not bad:
        for line in lines[1:]:
            line = line.rstrip("\r")
            if not line:
                continue
            fields = line.split("\t", len(TSV_COLUMNS) - 1)
            if len(fields) < len(TSV_COLUMNS):
                bad = True
                break
            try:
                level = int(fields[0])
                conf = float(fields[10])
                geometry = [int(fields[i]) for i in (2, 3, 4, 6, 7, 8, 9)] if level == _WORD_LEVEL else []
            except ValueError:
                bad = True
                break
            if level != _WORD_LEVEL:
                continue
            if conf == -1:
                continue
            if not math.isfinite(conf) or conf < 0 or conf > 100:
                bad = True
                break
            words.append(Word(fields[11], conf, *geometry))
    if bad:
        raise OcrEngineFailed("unreadable_output")
    return words


def page_confidence(words: list[Word]) -> float:
    """Mean of word confidences weighted by `len(text.strip())`, one decimal; no weight gives 0.0."""
    weights = [len(w.text.strip()) for w in words]
    total = sum(weights)
    if total == 0:
        return 0.0
    return round(sum(w.confidence * n for w, n in zip(words, weights)) / total, 1)


def document_confidence(pages: list[WorkerPage]) -> float:
    """Mean of page confidences weighted by page character counts, one decimal; all empty gives 0.0."""
    weights = [len(p.text.strip()) for p in pages]
    total = sum(weights)
    if total == 0:
        return 0.0
    return round(sum(p.confidence * n for p, n in zip(pages, weights)) / total, 1)


def _is_arabic_letter(char: str) -> bool:
    code = ord(char)
    return char.isalpha() and any(low <= code <= high for low, high in _ARABIC_RANGES)


def script_of(text: str) -> Script:
    """Exact integer counts of Arabic-script letters against all letters; no float arithmetic."""
    letters = [c for c in text if c.isalpha()]
    n = len(letters)
    if n == 0:
        return "none"
    a = sum(1 for c in letters if _is_arabic_letter(c))
    if Fraction(a, n) >= ARABIC_SCRIPT_SHARE:
        return "arabic"
    if Fraction(n - a, n) >= ARABIC_SCRIPT_SHARE:
        return "latin"
    return "mixed"


def has_split_line(words: list[Word]) -> bool:
    """True when parts of one visual line sit in different line groups (a wrong reading order that word
    confidences cannot see). Integer arithmetic only; two side-by-side columns trigger it too."""
    boxes: dict[tuple[int, int, int], list[int]] = {}
    for w in words:
        box = boxes.get((w.block, w.par, w.line))
        if box is None:
            boxes[(w.block, w.par, w.line)] = [w.left, w.top, w.left + w.width, w.top + w.height]
        else:
            box[0] = min(box[0], w.left)
            box[1] = min(box[1], w.top)
            box[2] = max(box[2], w.left + w.width)
            box[3] = max(box[3], w.top + w.height)
    active: list[list[int]] = []  # groups whose bottom is below the current top: the only candidates
    for left, top, right, bottom in sorted(boxes.values(), key=lambda b: b[1]):
        active = [b for b in active if b[3] > top]
        for other in active:
            overlap = min(bottom, other[3]) - max(top, other[1])
            smaller = min(bottom - top, other[3] - other[1])
            if 2 * overlap >= smaller and max(left, other[0]) >= min(right, other[2]):
                return True
        active.append([left, top, right, bottom])
    return False


def needs_review(confidence: float, empty: bool, split: bool = False) -> bool:
    return empty or split or confidence < LOW_CONFIDENCE


def document_needs_review(pages: list[WorkerPage]) -> bool:
    """Any page needs review, or the document confidence is below `LOW_CONFIDENCE`."""
    return any(p.needs_review for p in pages) or document_confidence(pages) < LOW_CONFIDENCE


def _probe_one(tools: dict, workdir: Path, flag: str, name: str, timeout_s: float, output_cap: int) -> str:
    path = tools.get("tesseract")
    if not path:
        raise OcrEngineUnavailable("tool_missing")
    out = workdir / name
    code = run_tool(path, [flag], cwd=workdir, timeout_s=timeout_s, step="probe", stdout_path=out)
    if code != 0:
        raise OcrEngineFailed("tool_failed")
    text = _decode(_read_file(out, output_cap))
    if text is None:
        raise OcrEngineFailed("unreadable_output")
    return text


def probe(tools: dict, workdir: Path, *, timeout_s: float, output_cap: int) -> EngineInfo:
    """Tesseract's version and installed languages, each output read with a cap."""
    version_text = _probe_one(tools, workdir, "--version", "probe-version.txt", timeout_s, output_cap)
    langs_text = _probe_one(tools, workdir, "--list-langs", "probe-langs.txt", timeout_s, output_cap)
    version_lines = [line.strip() for line in version_text.splitlines() if line.strip()]
    lang_lines = [line.strip() for line in langs_text.splitlines() if line.strip()]
    bad = not version_lines or not lang_lines or not lang_lines[0].startswith(_LANGS_HEADER)
    if bad:
        raise OcrEngineFailed("unreadable_output")
    return EngineInfo(version=version_lines[0], languages=tuple(lang_lines[1:]))


def ensure_languages(info: EngineInfo, requested: tuple[str, ...]) -> None:
    if any(language not in info.languages for language in requested):
        raise OcrEngineUnavailable("language_data_missing")


def read_page(
    png: Path,
    number: int,
    languages: tuple[str, ...],
    workdir: Path,
    limits: OcrLimits,
    deadline: float,
    tools: dict,
) -> WorkerPage:
    """One page through Tesseract (`txt` and `tsv`), measured; `deadline` is a `time.monotonic()` instant."""
    path = tools.get("tesseract")
    if not path:
        raise OcrEngineUnavailable("tool_missing")
    base = f"out-{number:04d}"
    code = run_tool(
        path,
        [png.name, base, "-l", "+".join(languages), "--dpi", "300", "--psm", str(TESSERACT_PSM), "txt", "tsv"],
        cwd=workdir,
        timeout_s=min(limits.tesseract_timeout_s, deadline - time.monotonic()),
        step="tesseract",
        page=number,
    )
    if code != 0:
        raise OcrEngineFailed("tool_failed", number)
    raw_txt = _read_file(workdir / f"{base}.txt", limits.tool_output_bytes)
    raw_tsv = _read_file(workdir / f"{base}.tsv", limits.tool_output_bytes)
    if raw_txt is None or raw_tsv is None:
        raise OcrEngineFailed("unreadable_output", number)
    words = _parse_tsv_for_page(_decode(raw_tsv) or "", number)
    text = _decode(raw_txt) or ""
    text = text.rstrip()
    truncated = len(text) > limits.max_page_chars
    if truncated:
        text = text[: limits.max_page_chars]
    counted = [w for w in words if w.text.strip()]
    empty = not text.strip() or not counted
    confidence = 0.0 if empty else page_confidence(words)
    return WorkerPage(
        number=number,
        text=text,
        confidence=confidence,
        word_count=len(counted),
        script=script_of(text),
        empty=empty,
        truncated=truncated,
        needs_review=needs_review(confidence, empty, has_split_line(words)),
    )


def _parse_tsv_for_page(tsv: str, number: int) -> list[Word]:
    words: list[Word] = []
    failed = False
    try:
        words = parse_tsv(tsv)
    except OcrEngineFailed:
        failed = True
    if failed:
        raise OcrEngineFailed("unreadable_output", number)
    return words
