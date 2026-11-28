"""ocr: reads a scanned document (PNG, JPEG, TIFF, PDF) given as bytes: Tesseract inside the platform, and for a public scan the platform's image reading.

Guarantees (R1 to R9), one line each:
- R1: no model call unless the effective level is public; then only through the platform's model gateway, from one file, and no other model or network client is imported
- R2: scan bytes go only to local processes the platform starts (the OCR worker and three tools), never through a shell
- R3: the engine is chosen by code from the effective level (`vision` for public only, else `tesseract` and nothing leaves the platform); every vision failure falls back to Tesseract for that page, with its reason
- R4: every result records engine, engine version, languages and confidence; every page records its engine, and its confidence (none for a vision page) and model
- R5: a read is bounded in time (deadline and kill grace), memory and size; errors are documented (R5a to R5d)
- R6: every file a read creates lives in a private temporary directory removed before the call returns
- R7: no log record and no error carries scan content or metadata; errors carry codes and page numbers only
- R8: OCR output is untrusted data: `trust="untrusted"`, text and measures only, wrapped by `for_model()`; a vision page always needs review
- R9: nothing is downloaded at run time; Tesseract (`ara`, `fra`) and Poppler are installed at build time

The thresholds (`LOW_CONFIDENCE`, `ARABIC_SCRIPT_SHARE`, the limits) are internal rules, not legal ones.
OCR text can hold personal data (names, phones, CIN, RNE): the consumer removes it before any model call.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from kernel.data_levels import DataLevel, effective_level, highest_level
from kernel.health import ModuleHealth
from modules.guards import contract as guards

SCHEMA = "ocr"  # PostgreSQL schema owned by this module (holds the version table only)

OcrEngine = Literal["tesseract", "vision"]
OcrLanguage = Literal["ara", "fra"]
ScanFormat = Literal["png", "jpeg", "tiff", "pdf"]
Script = Literal["arabic", "latin", "mixed", "none"]
RejectReason = Literal[
    "empty", "too_large", "unsupported_format", "malformed", "too_many_pages", "image_too_small", "image_too_large"
]
EngineFailure = Literal["tool_missing", "language_data_missing", "tool_failed", "unreadable_output"]
TimeoutStep = Literal["probe", "pdfinfo", "pdftoppm", "tesseract", "deadline"]
VisionFallback = Literal[
    "vision_off", "refused", "unavailable", "timeout", "empty", "malformed", "image_too_large", "failed"
]

LOW_CONFIDENCE = 60.0  # internal rule: below this mean word confidence a page or document needs review
ARABIC_SCRIPT_SHARE = Fraction(4, 5)  # internal rule: Arabic letters / all letters at or above this is "arabic"
REQUIRED_LANGUAGES = ("ara", "fra")
VISION_TASK = "ocr.read_page"  # registry task of the page-by-page vision read (public scans only)

_MIB = 1024 * 1024


@dataclass(frozen=True)
class OcrLimits:
    max_bytes: int = 20 * _MIB
    max_pages: int = 50
    min_side_px: int = 32
    max_side_px: int = 10_000
    max_page_pixels: int = 40_000_000
    pdf_scale_to: int = 3508
    max_page_chars: int = 20_000
    tool_output_bytes: int = 4 * _MIB
    worker_memory_bytes: int = 2 * 1024 * _MIB
    worker_file_bytes: int = 256 * _MIB
    worker_open_files: int = 64
    probe_timeout_s: float = 5
    pdfinfo_timeout_s: float = 10
    pdftoppm_timeout_s: float = 30
    tesseract_timeout_s: float = 60
    deadline_s: float = 300
    kill_grace_s: float = 2
    vision_image_bytes: int = 8 * _MIB
    vision_timeout_s: float = 60.0

    @property
    def result_bytes(self) -> int:
        return self.max_pages * self.max_page_chars * 4 + _MIB


DEFAULT_LIMITS = OcrLimits()


def _hide_input(exc: ValidationError, title: str) -> ValidationError:
    """The same validation error with every input replaced: scan bytes and text never reach a message."""
    lines: list[InitErrorDetails] = [
        {"type": PydanticCustomError(str(e["type"]), str(e["msg"])), "loc": tuple(e["loc"]), "input": "<hidden>"}
        for e in exc.errors(include_url=False, include_context=False, include_input=False)
    ]
    return ValidationError.from_exception_data(title, lines, hide_input=True)


class _PrivateModel(BaseModel):
    """Base of every model that can carry scan content: validation errors never carry the input, and
    assignment is refused without echoing the value (pydantic's own frozen error would echo it)."""

    model_config = ConfigDict(hide_input_in_errors=True)

    def __init__(self, /, **data):
        hidden = None
        try:
            super().__init__(**data)
        except ValidationError as exc:
            hidden = _hide_input(exc, type(self).__name__)
        if hidden is not None:
            raise hidden

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"{type(self).__name__} is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"{type(self).__name__} is immutable")


class ScanRequest(_PrivateModel):
    content: bytes  # no length constraint: the service checks the size so the caller gets ScanRejected
    level: DataLevel | None = None  # declared by the caller; None counts as confidential
    document_type: str | None = Field(None, pattern=r"^[a-z_]{1,64}$")
    languages: tuple[OcrLanguage, ...] = ("ara", "fra")
    reference: str | None = Field(None, pattern=r"^[A-Za-z0-9._:-]{1,64}$")

    @field_validator("languages")
    @classmethod
    def _languages_known_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("at least one language")
        if len(set(value)) != len(value):
            raise ValueError("no duplicate language")
        return value

    def __repr__(self) -> str:
        return f"ScanRequest(content_bytes={len(self.content)})"


class EngineRoute(BaseModel, frozen=True):
    engine: OcrEngine
    level: DataLevel
    leaves_platform: bool = False

    @model_validator(mode="after")
    def _vision_only_when_public(self) -> EngineRoute:
        if self.engine == "vision" and self.level != "public":
            raise ValueError("the vision engine is for the public level only")
        if self.leaves_platform != (self.engine == "vision"):
            raise ValueError("leaves_platform is true exactly for the vision engine")
        return self


class OcrPage(_PrivateModel):
    number: int = Field(ge=1)
    text: str
    confidence: float | None = Field(ge=0, le=100)  # None for a page read by a model: none comes from it
    word_count: int = Field(ge=0)
    script: Script
    empty: bool
    truncated: bool
    needs_review: bool
    engine: OcrEngine = "tesseract"
    model: str | None = None
    fallback: VisionFallback | None = None  # why a public page fell back to Tesseract

    @model_validator(mode="after")
    def _engine_fields_agree(self) -> OcrPage:
        if self.engine == "vision":
            if self.confidence is not None or not self.needs_review or not self.model or self.fallback:
                raise ValueError("a vision page has a model, no confidence, no fallback and needs review")
        elif self.confidence is None or self.model is not None:
            raise ValueError("a tesseract page has a confidence and no model")
        return self


class OcrResult(_PrivateModel):
    engine: OcrEngine
    engine_version: str = Field(min_length=1)
    languages: tuple[OcrLanguage, ...] = Field(min_length=1)
    level: DataLevel
    format: ScanFormat
    pages: list[OcrPage] = Field(min_length=1)
    confidence: float | None = Field(ge=0, le=100)  # None when every page was read by a model
    needs_review: bool
    trust: Literal["untrusted"] = "untrusted"
    source: Literal["ocr:tesseract", "ocr:vision"] = "ocr:tesseract"
    vision_task: str | None = None

    @model_validator(mode="after")
    def _engine_agrees_with_pages(self) -> OcrResult:
        if self.source != f"ocr:{self.engine}":
            raise ValueError("source must name the engine")
        if self.engine == "tesseract":
            if any(p.engine != "tesseract" or p.fallback for p in self.pages) or self.vision_task is not None:
                raise ValueError("a tesseract result has tesseract pages, no fallback and no vision task")
        elif self.level != "public" or self.vision_task != VISION_TASK:
            raise ValueError("a vision result is public and names the vision task")
        if any(p.engine == "vision" for p in self.pages) and not self.needs_review:
            raise ValueError("a result with a vision page needs review")
        return self

    def text(self) -> str:
        return "\n\f\n".join(p.text for p in self.pages)

    def for_model(self) -> list[str]:
        """Every page wrapped as untrusted data; personal data is the consumer's to redact first."""
        from modules.guards import contract as guards_contract
        return [
            guards_contract.wrap_untrusted(p.text, source=f"ocr:{p.engine}:page:{p.number}") for p in self.pages
        ]


class OcrError(Exception):
    """Base of the module's errors: carries codes, counts and page numbers, never content."""


def _page_suffix(page: int | None) -> str:
    return "" if page is None else f" (page {page})"


class ScanRejected(OcrError):
    def __init__(self, reason: RejectReason, page: int | None = None):
        super().__init__(reason, page)
        self.reason = reason
        self.page = page

    def __str__(self) -> str:
        return f"scan rejected: {self.reason}{_page_suffix(self.page)}"


class OcrTimeout(OcrError):
    def __init__(self, step: TimeoutStep, page: int | None = None):
        super().__init__(step, page)
        self.step = step
        self.page = page

    def __str__(self) -> str:
        return f"ocr timeout: {self.step}{_page_suffix(self.page)}"


class OcrEngineUnavailable(OcrError):
    def __init__(self, reason: EngineFailure):
        super().__init__(reason)
        self.reason = reason

    def __str__(self) -> str:
        return f"ocr engine unavailable: {self.reason}"


class OcrEngineFailed(OcrError):
    def __init__(self, reason: EngineFailure, page: int | None = None):
        super().__init__(reason, page)
        self.reason = reason
        self.page = page

    def __str__(self) -> str:
        return f"ocr engine failed: {self.reason}{_page_suffix(self.page)}"


def route_engine(level: DataLevel | None, document_type: str | None = None) -> EngineRoute:
    """Engine by code from the effective level: `vision` only for `public`, else `tesseract` (nothing leaves).
    The level is the highest of the declared one and the document type's (unknown type: confidential)."""
    levels = [effective_level(level)]
    if document_type:
        levels.append(guards.label_document(document_type))
    effective = highest_level(levels)
    if effective == "public":
        return EngineRoute(engine="vision", level=effective, leaves_platform=True)
    return EngineRoute(engine="tesseract", level=effective)


def read_scan(request: ScanRequest) -> OcrResult:
    """Read a scanned document with Tesseract, or page by page with the platform's image reading when the
    effective level is public (Tesseract is the fallback, never an error); raises `ScanRejected`, `OcrEngineUnavailable`,
    `OcrEngineFailed` or `OcrTimeout`, never anything carrying scan content."""
    from modules.ocr import service
    return service.read_scan(request)


def health() -> ModuleHealth:
    from modules.ocr import service
    return service.health()
