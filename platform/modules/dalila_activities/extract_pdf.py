"""PDF text extraction in a child process, one text per page (timeout, memory limit, nothing logged).

A subprocess, not `multiprocessing`: Celery prefork workers are daemonic and may not start children
that way. The text of the PDF never appears in an exception message, a log record or stderr. The caller
has already bounded the bytes it read (`max_pdf_bytes`); this function takes them as given.
"""

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_PLATFORM_DIR = Path(__file__).resolve().parents[2]

_REFUSALS = ("too_large", "encrypted")


class PdfExtractFailed(Exception):
    """Extraction produced no pages. `reason` is `too_large`, `encrypted`, `extract_failed` or `extract_timeout`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class PdfPages:
    pages: tuple[str, ...]  # one text per page, in page order; a page without a text layer is ""


def _child_command(max_pages: int, max_text_chars: int, memory_mb: int) -> list[str]:
    return [
        sys.executable, "-m", "modules.dalila_activities.pdf_child",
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
) -> PdfPages:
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
        if result["ok"] is not True:
            reason = result.get("reason")
            raise PdfExtractFailed(reason if reason in _REFUSALS else "extract_failed")
        pages = result["pages"]
        if not (isinstance(pages, list) and all(isinstance(t, str) for t in pages)):
            raise ValueError
    except PdfExtractFailed:
        raise
    except Exception:  # noqa: BLE001
        raise PdfExtractFailed("extract_failed") from None
    return PdfPages(pages=tuple(pages))
