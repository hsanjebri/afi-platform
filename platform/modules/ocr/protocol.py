"""Files exchanged between the platform process and the OCR worker (JSON in the private directory).

Every model hides its input in validation errors; a bad answer ends in `OcrEngineFailed("unreadable_output")`
raised after the `except` block, so no error carries a chain.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import Field, model_validator

from modules.ocr.contract import (
    EngineFailure,
    OcrEngineFailed,
    OcrEngineUnavailable,
    OcrError,
    OcrLanguage,
    OcrTimeout,
    RejectReason,
    ScanFormat,
    ScanRejected,
    Script,
    TimeoutStep,
    _PrivateModel,
)
from modules.ocr.runner import read_capped

REQUEST_FILE = "request.json"
RESULT_FILE = "result.json"
ERROR_FILE = "error.json"

WorkerKind = Literal["rejected", "timeout", "unavailable", "failed"]
_REASONS: dict[str, tuple[str, ...]] = {
    "rejected": get_args(RejectReason),
    "timeout": get_args(TimeoutStep),
    "unavailable": get_args(EngineFailure),
    "failed": get_args(EngineFailure),
}


class WorkerRequest(_PrivateModel):
    format: ScanFormat
    languages: tuple[OcrLanguage, ...] = Field(min_length=1)
    limits: dict[str, Any]
    tools: dict[str, str | None]
    seconds_left: float


class WorkerPage(_PrivateModel):
    number: int = Field(ge=1)
    text: str
    confidence: float = Field(ge=0, le=100)
    word_count: int = Field(ge=0)
    script: Script
    empty: bool
    truncated: bool
    needs_review: bool


class WorkerResult(_PrivateModel):
    engine_version: str = Field(min_length=1)
    pages: list[WorkerPage] = Field(min_length=1)
    confidence: float = Field(ge=0, le=100)
    needs_review: bool


class WorkerError(_PrivateModel):
    kind: WorkerKind
    reason: str
    page: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _reason_matches_kind(self) -> "WorkerError":
        if self.reason not in _REASONS[self.kind]:
            raise ValueError("reason does not belong to kind")
        return self


def write_json(path: Path, model: _PrivateModel) -> None:
    path.write_text(model.model_dump_json(), encoding="utf-8")


def _parse(data: bytes, model: type[WorkerResult] | type[WorkerError]) -> WorkerResult | WorkerError | None:
    """The validated answer, or None when it cannot be decoded, parsed or validated."""
    parsed = None
    try:
        parsed = model(**json.loads(data.decode("utf-8")))
    except Exception:
        parsed = None
    return parsed


def read_answer(workdir: Path, cap: int) -> WorkerResult | WorkerError:
    """`error.json` when present, else `result.json`; anything unreadable is `unreadable_output`."""
    error_path = workdir / ERROR_FILE
    result_path = workdir / RESULT_FILE
    answer: WorkerResult | WorkerError | None = None
    if error_path.is_file():
        answer = _parse(read_capped(error_path, cap), WorkerError)
    elif result_path.is_file():
        answer = _parse(read_capped(result_path, cap), WorkerResult)
    if answer is None:
        raise OcrEngineFailed("unreadable_output")
    return answer


def to_exception(err: WorkerError) -> OcrError:
    """The documented exception for a worker error; the caller raises it outside any `except` block."""
    if err.kind == "rejected":
        return ScanRejected(err.reason, err.page)  # type: ignore[arg-type]
    if err.kind == "timeout":
        return OcrTimeout(err.reason, err.page)  # type: ignore[arg-type]
    if err.kind == "unavailable":
        return OcrEngineUnavailable(err.reason)  # type: ignore[arg-type]
    return OcrEngineFailed(err.reason, err.page)  # type: ignore[arg-type]
