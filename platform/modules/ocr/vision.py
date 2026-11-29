"""Vision step of a public read, in the parent process (the only `ocr` file that may name the model service).

Tesseract has already read every page. For a route that leaves the platform, each page image is read again
by a model through the `read_image` operation of the model service contract; any failure keeps the Tesseract
page and records why (`fallback`). Nothing here raises, logs, or carries image bytes or text: a page image is
opened only after `lstat` shows a plain file with one link, with `O_NONBLOCK | O_NOFOLLOW`, and `fstat` must
show the same file; a model's text is untrusted OCR output, forced to review.
"""
from __future__ import annotations

import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from kernel.data_levels import DataLevel
from modules.inference import contract as inference
from modules.ocr import tesseract
from modules.ocr.contract import VISION_TASK, OcrLimits, OcrPage, VisionFallback
from modules.ocr.protocol import WorkerPage, WorkerResult

MIN_VISION_LEFT_S = 1.0  # no model call starts with less time than this before the deadline
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
STOPPING_REASONS: tuple[VisionFallback, ...] = ("refused", "vision_off", "unavailable")
_CONTROL = re.compile("[\x00-\x08\x0b\x0e-\x1f\ud800-\udfff]")  # C0 except tab, LF, FF, CR; lone surrogates


@dataclass(frozen=True)
class VisionOutcome:
    pages: list[OcrPage]
    confidence: float | None
    needs_review: bool
    vision_pages: int


def vision_ready() -> bool:
    """True when the vision task exists and one model of its chain is enabled and reads images; never raises."""
    try:
        task = next((t for t in inference.list_tasks() if t.task == VISION_TASK), None)
        if task is None or task.operation != "read_image":
            return False
        chain = {task.model, *task.fallbacks}
        return any(m.id in chain and m.enabled and "read_image" in m.operations for m in inference.list_models())
    except Exception:
        return False


def _same_plain_file(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def read_page_image(workdir: Path, number: int, cap: int) -> bytes | VisionFallback:
    """The PNG bytes of `page-NNNN.png`, or the fallback reason. Cannot block: a non-regular file is never opened."""
    path = workdir / f"page-{number:04d}.png"
    try:
        before = os.lstat(path)
        if not _same_plain_file(before):
            return "failed"
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return "failed"
    try:
        after = os.fstat(fd)
        if not _same_plain_file(after) or (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino):
            return "failed"
        if after.st_size > cap:
            return "image_too_large"
        chunks: list[bytes] = []
        total = 0
        while total <= cap:
            chunk = os.read(fd, min(1 << 20, cap + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        data = b"".join(chunks)
    except OSError:
        return "failed"
    finally:
        os.close(fd)
    if len(data) > cap:
        return "image_too_large"
    if not data.startswith(PNG_SIGNATURE):
        return "failed"
    return data


def read_page(
    png: bytes,
    *,
    languages: tuple[str, ...],
    level: DataLevel,
    deadline_s: float,
) -> tuple[str, str] | VisionFallback:
    """`(text, model id)` read by the model, or the fallback reason; never raises, nothing is logged."""
    reply = None
    reason: VisionFallback | None = None
    try:
        request = inference.ReadImageRequest(
            task=VISION_TASK, image=png, mime_type="image/png", languages=languages, level=level,
            deadline_s=deadline_s,
        )
        reply = inference.read_image(request)
    except inference.PolicyBlocked:
        reason = "refused"
    except (inference.UnknownTask, inference.OperationMismatch):
        reason = "vision_off"
    except inference.NoModelAvailable:
        reason = "unavailable"
    except Exception:
        reason = "failed"
    if reason is not None or reply is None:
        return reason or "failed"
    text = reply.text
    if _CONTROL.search(text):
        return "malformed"
    if not text.strip():
        return "empty"
    return text, reply.usage.model


def vision_page(number: int, text: str, model: str, limits: OcrLimits) -> OcrPage:
    """A page read by the model, post-processed like a Tesseract page; confidence None, review forced."""
    text = text.rstrip()
    truncated = len(text) > limits.max_page_chars
    if truncated:
        text = text[: limits.max_page_chars]
    return OcrPage(
        number=number,
        text=text,
        confidence=None,
        word_count=len(text.split()),
        script=tesseract.script_of(text),
        empty=not text.strip(),
        truncated=truncated,
        needs_review=True,
        engine="vision",
        model=model,
    )


def _fallback_page(page: WorkerPage, reason: VisionFallback) -> OcrPage:
    return OcrPage(**page.model_dump(), fallback=reason)


def apply(
    answer: WorkerResult,
    *,
    level: DataLevel,
    languages: tuple[str, ...],
    workdir: Path,
    limits: OcrLimits,
    began: float,
) -> VisionOutcome:
    """Every page of the Tesseract answer, replaced by the model's reading where it succeeded."""
    stop: VisionFallback | None = None if vision_ready() else "vision_off"
    cap = min(limits.vision_image_bytes, inference.MAX_IMAGE_BYTES)
    pages: list[OcrPage] = []
    read_by_tesseract: list[WorkerPage] = []
    vision_pages = 0
    for page in answer.pages:
        outcome: tuple[str, str] | VisionFallback
        left = limits.deadline_s - (time.monotonic() - began)
        if stop is None and left < MIN_VISION_LEFT_S:
            stop = "timeout"
        if stop is not None:
            outcome = stop
        else:
            png = read_page_image(workdir, page.number, cap)
            if isinstance(png, bytes):
                outcome = read_page(
                    png, languages=languages, level=level, deadline_s=min(limits.vision_timeout_s, left),
                )
            else:
                outcome = png
        if isinstance(outcome, str):
            if outcome in STOPPING_REASONS:
                stop = outcome
            pages.append(_fallback_page(page, outcome))
            read_by_tesseract.append(page)
        else:
            pages.append(vision_page(page.number, outcome[0], outcome[1], limits))
            vision_pages += 1
    if vision_pages == 0:
        return VisionOutcome(pages, answer.confidence, answer.needs_review, 0)
    confidence = tesseract.document_confidence(read_by_tesseract) if read_by_tesseract else None
    return VisionOutcome(pages, confidence, True, vision_pages)
