"""OCR worker process: `python -I -B worker.py <workdir>`. Reads `request.json`, does every parsing step
(Pillow, pdfinfo, pdftoppm, tesseract) and writes `result.json` or `error.json` in the same directory.

It prints nothing, logs nothing and writes no bytecode; the platform process kills its whole group
when it is done with it. Errors carry codes and page numbers only.
"""
import sys

sys.dont_write_bytecode = True

import logging
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # isolated mode adds nothing
logging.disable(logging.CRITICAL)
warnings.simplefilter("ignore")

import time

from modules.ocr import tesseract
from modules.ocr.contract import (
    OcrEngineFailed,
    OcrEngineUnavailable,
    OcrError,
    OcrLimits,
    OcrTimeout,
    ScanRejected,
)
from modules.ocr.protocol import (
    ERROR_FILE,
    REQUEST_FILE,
    RESULT_FILE,
    WorkerError,
    WorkerRequest,
    WorkerResult,
    write_json,
)
from modules.ocr.runner import apply_limits, read_capped
from modules.ocr.scan_input import prepare_pages

REQUEST_CAP = 64 * 1024
INPUT_FILE = "in.bin"


def _error_of(exc: OcrError) -> WorkerError:
    if isinstance(exc, ScanRejected):
        return WorkerError(kind="rejected", reason=exc.reason, page=exc.page)
    if isinstance(exc, OcrTimeout):
        return WorkerError(kind="timeout", reason=exc.step, page=exc.page)
    if isinstance(exc, OcrEngineUnavailable):
        return WorkerError(kind="unavailable", reason=exc.reason)
    if isinstance(exc, OcrEngineFailed):
        return WorkerError(kind="failed", reason=exc.reason, page=exc.page)
    return WorkerError(kind="failed", reason="tool_failed")


def _read(workdir: Path) -> WorkerResult:
    request = WorkerRequest.model_validate_json(read_capped(workdir / REQUEST_FILE, REQUEST_CAP))
    limits = OcrLimits(**request.limits)
    apply_limits(limits)
    deadline = time.monotonic() + request.seconds_left
    tools = request.tools
    if not tools.get("tesseract"):
        raise OcrEngineUnavailable("tool_missing")
    info = tesseract.probe(
        tools,
        workdir,
        timeout_s=min(limits.probe_timeout_s, deadline - time.monotonic()),
        output_cap=limits.tool_output_bytes,
    )
    tesseract.ensure_languages(info, request.languages)
    pages_png = prepare_pages(workdir / INPUT_FILE, request.format, workdir, limits, deadline, tools)
    pages = []
    for number, png in enumerate(pages_png, start=1):
        if time.monotonic() >= deadline:
            raise OcrTimeout("deadline", number)
        pages.append(tesseract.read_page(png, number, request.languages, workdir, limits, deadline, tools))
    return WorkerResult(
        engine_version=info.version,
        pages=pages,
        confidence=tesseract.document_confidence(pages),
        needs_review=tesseract.document_needs_review(pages),
    )


def main(workdir: Path) -> int:
    answer: WorkerResult | WorkerError | None = None
    code = 0
    try:
        answer = _read(workdir)
    except OcrError as exc:
        answer = _error_of(exc)
    except BaseException:
        answer = WorkerError(kind="failed", reason="tool_failed")
        code = 1
    target = RESULT_FILE if isinstance(answer, WorkerResult) else ERROR_FILE
    try:
        write_json(workdir / target, answer)
    except BaseException:
        code = 1
        try:
            write_json(workdir / ERROR_FILE, WorkerError(kind="failed", reason="tool_failed"))
        except BaseException:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
