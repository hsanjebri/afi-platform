"""PDF text extraction in a child process (timeout, memory limit, nothing logged).

A subprocess, not `multiprocessing`: Celery prefork workers are daemonic and may not start children
that way. The text of the PDF never appears in an exception message, a log record or stderr.
"""

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

MIN_TEXT_CHARS = 20

_PLATFORM_DIR = Path(__file__).resolve().parents[2]


class PdfExtractFailed(Exception):
    """Extraction produced no usable text. `reason` is one of the four classes below."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class PdfText:
    visible: str  # every page's text, joined with a blank line
    source: str  # `visible` plus every metadata key and value (and the raw XMP packet)
    pages: int


def _child_command(max_pages: int, max_text_chars: int, memory_mb: int) -> list[str]:
    return [
        sys.executable, "-m", "modules.dalila_sources.pdf_child",
        str(max_pages), str(max_text_chars), str(memory_mb),
    ]


def extract_pdf(
    body: bytes,
    *,
    timeout_s: float,
    max_pages: int,
    max_text_chars: int,
    memory_mb: int,
    command: list[str] | None = None,
) -> PdfText:
    argv = command if command is not None else _child_command(max_pages, max_text_chars, memory_mb)
    try:
        completed = subprocess.run(
            argv,
            input=body,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout_s,
            cwd=_PLATFORM_DIR,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise PdfExtractFailed("extract_timeout") from None
    except Exception:  # noqa: BLE001 - never let an OS error text travel
        raise PdfExtractFailed("extract_failed") from None
    if completed.returncode != 0:
        raise PdfExtractFailed("extract_failed")

    try:
        result = json.loads(completed.stdout)
        ok = result["ok"]
        if ok is not True:
            reason = result.get("reason")
            raise PdfExtractFailed("too_large" if reason == "too_large" else "extract_failed")
        pages_text = result["pages_text"]
        metadata = result["metadata"]
        if not (
            isinstance(pages_text, list)
            and all(isinstance(t, str) for t in pages_text)
            and isinstance(metadata, dict)
            and all(isinstance(k, str) and isinstance(v, str) for k, v in metadata.items())
        ):
            raise ValueError
    except PdfExtractFailed:
        raise
    except Exception:  # noqa: BLE001
        raise PdfExtractFailed("extract_failed") from None

    visible = "\n\n".join(pages_text)
    if sum(1 for ch in visible if not ch.isspace()) < MIN_TEXT_CHARS:
        raise PdfExtractFailed("no_text")
    metadata_text = "\n".join(f"{k}\n{v}" for k, v in metadata.items())
    source = f"{visible}\n\n{metadata_text}" if metadata_text else visible
    return PdfText(visible=visible, source=source, pages=len(pages_text))
