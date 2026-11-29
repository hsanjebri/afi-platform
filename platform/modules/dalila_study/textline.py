"""The one line primitive of the study: every string drawn in the PDF goes through this module.

Text is wrapped in logical order, its embedding levels come from `fpdf.bidi.BidiParagraph` (UAX #9, brackets
paired by rule N0), and each line is cut into pieces that are measured and placed in visual order (rule L2) but
drawn in logical order. So the page looks as the bidi algorithm orders it, while the content stream, and the text
extracted from it, keeps the logical order. Odd-level words are further split into strong right-to-left chunks and
neutral chunks, each drawn as its own cell, so that brackets and punctuation glued to Arabic extract in place.
"""
import io
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fpdf import FPDF
from fpdf.bidi import BidiParagraph
from fpdf.enums import TextDirection
from pypdf import PdfReader

Base = Literal["ltr", "rtl"]
Align = Literal["left", "right"]

FONT_FAMILY = "DejaVu"
FONT_PATH = Path(__file__).resolve().parent / "fonts" / "DejaVuSans.ttf"
_SCRATCH_SIZE = 10.0
_SCRATCH_WIDTH = 5000.0  # mm; wide enough that a scratch value is never wrapped
_BIDI_CONTROLS = frozenset("‎‏‪‫‬‭‮⁦⁧⁨⁩")


@dataclass(frozen=True)
class Run:
    level: int
    text: str
    space: bool = False


def strip_controls(text: str) -> str:
    """Remove the Unicode bidi control characters."""
    return "".join(ch for ch in text if ch not in _BIDI_CONTROLS)


def new_document(*, rtl: bool = False, page_format: str | tuple[float, float] = "A4") -> FPDF:
    """A one-page document with the vendored font selected, shaping on, and no cell margin."""
    pdf = FPDF(format=page_format)
    pdf.add_font(FONT_FAMILY, "", str(FONT_PATH))
    pdf.set_font(FONT_FAMILY, size=_SCRATCH_SIZE)
    pdf.set_text_shaping(True)
    pdf.set_auto_page_break(False)
    pdf.c_margin = 0
    if rtl:
        pdf.set_lang("ar")
    pdf.add_page()
    return pdf


def _is_strong_rtl(ch: str) -> bool:
    return unicodedata.bidirectional(ch) in ("R", "AL")


def _chunks(word: str) -> list[str]:
    """Split a word into maximal strong right-to-left chunks and chunks of everything else.

    A non-spacing mark stays with the character before it.
    """
    out: list[str] = []
    kind: bool | None = None
    for ch in word:
        if unicodedata.bidirectional(ch) == "NSM" and out:
            out[-1] += ch
            continue
        strong = _is_strong_rtl(ch)
        if strong == kind:
            out[-1] += ch
        else:
            out.append(ch)
            kind = strong
    return out


def bidi_runs(text: str, base: Base) -> list[Run]:
    """Logical-order runs of a single line: equal level, whitespace apart, odd-level words in chunks."""
    text = strip_controls(text)
    if not text:
        return []
    direction = TextDirection.RTL if base == "rtl" else TextDirection.LTR
    chars = BidiParagraph(text, base_direction=direction).get_characters_with_embedding_level()
    chars = sorted(chars, key=lambda c: c.character_index)
    pieces: list[Run] = []
    for c in chars:
        space = c.character.isspace()
        last = pieces[-1] if pieces else None
        if last is not None and last.space == space and last.level == c.embedding_level:
            pieces[-1] = Run(last.level, last.text + c.character, space)
        else:
            pieces.append(Run(c.embedding_level, c.character, space))
    # A whitespace piece takes the lower of its neighbours' levels.
    for i, piece in enumerate(pieces):
        if not piece.space:
            continue
        neighbours = [pieces[j].level for j in (i - 1, i + 1) if 0 <= j < len(pieces) and not pieces[j].space]
        if neighbours:
            pieces[i] = Run(min(neighbours), piece.text, True)
    merged: list[Run] = []
    for piece in pieces:
        if merged and merged[-1].space == piece.space and merged[-1].level == piece.level:
            merged[-1] = Run(piece.level, merged[-1].text + piece.text, piece.space)
        else:
            merged.append(piece)
    out: list[Run] = []
    for piece in merged:
        if piece.level % 2 == 1 and not piece.space:
            out.extend(Run(piece.level, chunk) for chunk in _chunks(piece.text))
        else:
            out.append(piece)
    return out


def visual_order(runs: list[Run]) -> list[int]:
    """Indices of the runs from left to right on the page (UAX #9 rule L2)."""
    order = list(range(len(runs)))
    if not runs:
        return order
    levels = [r.level for r in runs]
    odd = [lv for lv in levels if lv % 2 == 1]
    if not odd:
        return order
    lowest_odd = min(odd)
    for level in range(max(levels), lowest_odd - 1, -1):
        i = 0
        while i < len(order):
            if levels[order[i]] >= level:
                j = i
                while j < len(order) and levels[order[j]] >= level:
                    j += 1
                order[i:j] = reversed(order[i:j])
                i = j
            else:
                i += 1
    return order


def _shape(pdf: FPDF, run: Run) -> None:
    if run.level % 2 == 1 and not run.space:
        pdf.set_text_shaping(True, direction="rtl", script="arab", language="ar")
    else:
        pdf.set_text_shaping(True, direction="ltr", script="latn")


def _widths(pdf: FPDF, runs: list[Run]) -> list[float]:
    widths = []
    for run in runs:
        _shape(pdf, run)
        widths.append(pdf.get_string_width(run.text))
    return widths


def _line_width(pdf: FPDF, line: str, base: Base) -> float:
    return sum(_widths(pdf, bidi_runs(line, base)))


def wrap(pdf: FPDF, text: str, width: float, base: Base) -> list[str]:
    """Wrap greedily at spaces, in logical order; a word wider than the width breaks by characters."""
    lines: list[str] = []
    current = ""

    def fits(candidate: str) -> bool:
        return _line_width(pdf, candidate, base) <= width

    for word in strip_controls(text).split():
        candidate = f"{current} {word}" if current else word
        if fits(candidate):
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        while not fits(word) and len(word) > 1:
            cut = 1
            while cut < len(word) - 1 and fits(word[: cut + 1]):
                cut += 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines


def draw_text(
    pdf: FPDF, text: str, *, x: float, y: float, width: float, line_height: float, base: Base, align: Align
) -> float:
    """Draw the text inside [x, x + width], return the new y; the cursor is left at (x, new y)."""
    saved_margin = pdf.c_margin
    pdf.c_margin = 0
    try:
        for line in wrap(pdf, text, width, base):
            runs = bidi_runs(line, base)
            widths = _widths(pdf, runs)
            positions = [0.0] * len(runs)
            cursor = 0.0
            for index in visual_order(runs):
                positions[index] = cursor
                cursor += widths[index]
            start = x + width - cursor if align == "right" else x
            for run, run_width, offset in zip(runs, widths, positions):
                _shape(pdf, run)
                pdf.set_xy(start + offset, y)
                pdf.cell(w=run_width, h=line_height, text=run.text)
            y += line_height
    finally:
        pdf.c_margin = saved_margin
    pdf.set_xy(x, y)
    return y


def _normalise(text: str) -> str:
    return " ".join(text.split())


def round_trips(value: str, base: Base) -> bool:
    """Draw the value alone on a scratch page and check that pypdf extracts it exactly."""
    value = strip_controls(value)
    pdf = new_document(page_format=(_SCRATCH_WIDTH, 50.0))
    draw_text(pdf, value, x=1.0, y=1.0, width=_SCRATCH_WIDTH - 2.0, line_height=5.0, base=base,
              align="right" if base == "rtl" else "left")
    reader = PdfReader(io.BytesIO(bytes(pdf.output())))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    return _normalise(extracted) == _normalise(value)


def draw_value(
    pdf: FPDF, value: str, *, x: float, y: float, width: float, line_height: float, base: Base, align: Align
) -> bool:
    """Draw a data-borne value if it round-trips; else as an isolated LTR cell; else draw nothing.

    Returns False when nothing was drawn, so the caller prints the code instead. After a True the cursor is at
    (x, y below the value).
    """
    if round_trips(value, base):
        draw_text(pdf, value, x=x, y=y, width=width, line_height=line_height, base=base, align=align)
        return True
    if round_trips(value, "ltr"):
        draw_text(pdf, value, x=x, y=y, width=width, line_height=line_height, base="ltr", align=align)
        return True
    return False
