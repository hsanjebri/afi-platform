"""ocr implementation: the platform-process side of a read (route, check bytes, hand over, collect).

Nothing here parses a scan and Pillow is never imported: the OCR worker process does every parsing step.
Every error is raised after leaving any `except` block, so none carries a `__cause__` or `__context__`.
"""
from __future__ import annotations

import logging
import shutil
import sys
import time
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

from kernel.health import ModuleHealth
from modules.ocr import tesseract, vision
from modules.ocr.contract import (
    DEFAULT_LIMITS,
    REQUIRED_LANGUAGES,
    SCHEMA,
    VISION_TASK,
    OcrEngineFailed,
    OcrEngineUnavailable,
    OcrError,
    OcrLimits,
    OcrResult,
    OcrTimeout,
    ScanRequest,
    route_engine,
)
from modules.ocr.protocol import (
    ERROR_FILE,
    REQUEST_FILE,
    RESULT_FILE,
    WorkerError,
    WorkerRequest,
    read_answer,
    to_exception,
    write_json,
)
from modules.ocr.runner import finish_group, resolve_tools, start
from modules.ocr.scan_input import check_size, sniff

logger = logging.getLogger(__name__)

WORKER_PATH = Path(__file__).resolve().with_name("worker.py")
INPUT_FILE = "in.bin"

_health_ok: ModuleHealth | None = None  # a successful probe is kept for the life of the process


def _worker_command(workdir: Path, worker_argv: list[str] | None) -> list[str]:
    if worker_argv is not None:
        return [*worker_argv, str(workdir)]
    return [sys.executable, "-I", "-B", str(WORKER_PATH), str(workdir)]


def _read(
    request: ScanRequest,
    limits: OcrLimits,
    resolve: Callable[[str], str | None],
    worker_argv: list[str] | None,
    began: float,
) -> OcrResult:
    route = route_engine(request.level, request.document_type)
    check_size(len(request.content), limits)
    fmt = sniff(request.content)
    tools = resolve_tools(resolve)
    if tools["tesseract"] is None:
        raise OcrEngineUnavailable("tool_missing")
    with TemporaryDirectory(prefix="afi-ocr-") as name:
        workdir = Path(name)
        (workdir / INPUT_FILE).write_bytes(request.content)
        handover = WorkerRequest(
            format=fmt,
            languages=request.languages,
            limits=asdict(limits),
            tools=dict(tools),
            seconds_left=max(0.0, limits.deadline_s - (time.monotonic() - began)),
        )
        write_json(workdir / REQUEST_FILE, handover)
        left = limits.deadline_s - (time.monotonic() - began)
        if left <= 0:
            raise OcrTimeout("deadline")
        proc = start(_worker_command(workdir, worker_argv), cwd=workdir, stdout_path=None, new_group=True)
        returncode, timed_out = finish_group(proc, left, grace_s=limits.kill_grace_s / 2)
        if timed_out or returncode is None:
            raise OcrTimeout("deadline")
        if not (workdir / ERROR_FILE).is_file() and not (workdir / RESULT_FILE).is_file() and returncode != 0:
            raise OcrEngineFailed("tool_failed")
        answer = read_answer(workdir, limits.result_bytes)
        if isinstance(answer, WorkerError):
            raise to_exception(answer)
        if route.engine == "vision":
            outcome = vision.apply(
                answer, level=route.level, languages=request.languages, workdir=workdir, limits=limits, began=began,
            )
            return OcrResult(
                engine="vision",
                engine_version=answer.engine_version,
                languages=request.languages,
                level=route.level,
                format=fmt,
                pages=outcome.pages,
                confidence=outcome.confidence,
                needs_review=outcome.needs_review,
                source="ocr:vision",
                vision_task=VISION_TASK,
            )
        return OcrResult(
            engine=route.engine,
            engine_version=answer.engine_version,
            languages=request.languages,
            level=route.level,
            format=fmt,
            pages=[page.model_dump() for page in answer.pages],
            confidence=answer.confidence,
            needs_review=answer.needs_review,
        )


def _confidence_text(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}"


def read_scan(
    request: ScanRequest,
    *,
    limits: OcrLimits = DEFAULT_LIMITS,
    resolve: Callable[[str], str | None] = shutil.which,
    worker_argv: list[str] | None = None,
) -> OcrResult:
    began = time.monotonic()
    result: OcrResult | None = None
    error: OcrError | None = None
    try:
        result = _read(request, limits, resolve, worker_argv, began)
    except OcrError as exc:
        error = exc
    except Exception as exc:
        logger.warning("ocr read failed class=%s", type(exc).__name__)
        error = None
    duration_ms = int((time.monotonic() - began) * 1000)
    if result is not None:
        logger.info(
            "ocr read format=%s pages=%d bytes=%d engine=%s confidence=%s vision_pages=%d duration_ms=%d",
            result.format, len(result.pages), len(request.content), result.engine,
            _confidence_text(result.confidence), sum(page.engine == "vision" for page in result.pages), duration_ms,
        )
        return result
    if error is not None:
        code = getattr(error, "reason", None) or getattr(error, "step", None)
        logger.warning(
            "ocr read refused class=%s code=%s duration_ms=%d",
            type(error).__name__, code, duration_ms,
        )
        raise error
    raise OcrEngineFailed("tool_failed")


def _degraded(missing: list[str]) -> ModuleHealth:
    return ModuleHealth(module="ocr", status="degraded", db_schema=SCHEMA, details={"missing": missing})


def health(*, resolve: Callable[[str], str | None] = shutil.which) -> ModuleHealth:
    """Never raises: `ok` when Tesseract (ara, fra), pdfinfo and pdftoppm are found, else `degraded`."""
    global _health_ok
    if _health_ok is not None:
        return _health_ok
    try:
        tools = resolve_tools(resolve)
        missing = [name for name, path in tools.items() if path is None]
        version = ""
        if tools["tesseract"] is not None:
            with TemporaryDirectory(prefix="afi-ocr-") as name:
                info = tesseract.probe(
                    dict(tools),
                    Path(name),
                    timeout_s=DEFAULT_LIMITS.probe_timeout_s,
                    output_cap=DEFAULT_LIMITS.tool_output_bytes,
                )
            version = info.version
            missing += [f"lang:{lang}" for lang in REQUIRED_LANGUAGES if lang not in info.languages]
        if missing:
            return _degraded(missing)
        _health_ok = ModuleHealth(
            module="ocr",
            status="ok",
            db_schema=SCHEMA,
            details={"engine": "tesseract", "version": version, "languages": list(REQUIRED_LANGUAGES), "pdf": True},
        )
        return _health_ok
    except Exception:
        return _degraded(["tesseract"])
