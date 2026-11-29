"""language: language and script detection, Arabic normalisation, Tunisian Arabizi conversion and reply rewriting.

Eight languages: Tunisian (aeb, Arabic script or Arabizi), Algerian (arq), Libyan (ayl), standard Arabic (ar),
French, English, German and Turkish. Detection and the Arabizi baseline are deterministic code; a decision model
is asked only when the code is not confident, and a rewritten reply is accepted only when code finds every fact
unchanged. With no model available every function still answers from code, flagged.

Models are reached through `modules.inference.contract` only.
"""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth

SCHEMA = None  # owns no tables
FUNCTIONS = ['detect', 'normalize_arabic', 'fact_tokens', 'arabizi_to_arabic', 'rewrite_reply', 'evaluate_detection', 'number_words_to_digits']
MODEL_TASKS = ['language.detect', 'language.rewrite_reply', 'language.arabizi_refine']

LanguageCode = Literal["fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl"]
Script = Literal["Arab", "Latn"]
VarietyCode = Literal["fr", "ar", "en", "de", "tr", "aeb", "aeb-Latn", "arq", "ayl"]
ALLOWED_SCRIPTS: dict[LanguageCode, tuple[Script, ...]] = {
    "fr": ("Latn",), "en": ("Latn",), "de": ("Latn",), "tr": ("Latn",),
    "ar": ("Arab",), "arq": ("Arab",), "ayl": ("Arab",), "aeb": ("Arab", "Latn")}
ModelStatus = Literal["not_needed", "not_allowed", "used", "rejected", "overruled",
                      "unavailable", "blocked", "timeout", "busy", "not_trusted"]
# How a model's answer is adopted when the code is not confident:
#   record_only: the choice is recorded in model_choice and never adopted.
#   unguarded:   adopted whenever the basic checks pass (the measured baseline; can add confident errors).
#   keep_low:    adopted, but the confidence stays below the confident line.
#   top_two:     adopted only when the choice is among the code's two best candidates.
#   no_arq_ayl:  never adopted into or out of Algerian (arq) or Libyan (ayl).
#   guarded:     top_two, no_arq_ayl and keep_low together (the default).
AdoptionPolicy = Literal["record_only", "unguarded", "keep_low", "top_two", "no_arq_ayl", "guarded"]
ADOPTION_POLICIES: tuple[AdoptionPolicy, ...] = (
    "record_only", "guarded", "top_two", "no_arq_ayl", "keep_low", "unguarded")  # tie-break order: adopts least first
RewriteReason = Literal["rewritten", "same_language", "too_long", "empty_reply", "unavailable", "blocked",
                        "timeout", "busy", "empty_output", "unchanged_output", "facts_changed",
                        "wrong_script", "length_out_of_bounds", "wrong_language"]


def variety_code(language: LanguageCode, script: Script) -> VarietyCode:
    """The evaluation label of a language in a script: Tunisian in Latin script is "aeb-Latn"."""
    if language not in ALLOWED_SCRIPTS or script not in ALLOWED_SCRIPTS[language]:
        raise ValueError("script not allowed for this language")
    return "aeb-Latn" if (language, script) == ("aeb", "Latn") else language


class Detection(BaseModel):
    language: LanguageCode | None  # None only when the text has no Arabic or Latin letter
    script: Script | None
    confidence: float  # [0, 1]: computed by code, or the model's probability (decided_by says which)
    low_confidence: bool
    decided_by: Literal["code", "model", "none"]
    model_status: ModelStatus
    mixed: bool  # cues of a second candidate were found
    model_choice: LanguageCode | None = None  # what the model chose, recorded even when not adopted

    @model_validator(mode="after")
    def _language_and_script(self):
        if (self.language is None) != (self.script is None):
            raise ValueError("language and script are both None or both set")
        if self.language is not None and self.script not in ALLOWED_SCRIPTS[self.language]:
            raise ValueError("script not allowed for this language")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        return self


class Conversion(BaseModel):
    text: str
    converted_words: int
    kept_words: int
    protected_tokens: int
    refined: bool  # True only when a model refinement passed every check
    model_status: ModelStatus


class Rewrite(BaseModel):
    text: str  # the rewritten reply, or the original reply byte-identical
    rewritten: bool
    language: LanguageCode  # the requested target
    script: Script
    reason: RewriteReason

    @model_validator(mode="after")
    def _valid_pair(self):
        if self.script not in ALLOWED_SCRIPTS[self.language]:
            raise ValueError("script not allowed for this language")
        return self


class LabelledText(BaseModel):
    text: str
    variety: VarietyCode | None
    kind: str = "plain"


class VarietyScore(BaseModel):
    n: int
    correct: int
    accuracy: float
    confident_errors: int


class DetectionReport(BaseModel):
    kind: Literal["self_test"] = "self_test"  # never a product result
    path: Literal["code", "code_and_model"]
    per_variety: dict[str, VarietyScore]  # VarietyCode keys, plus "none"
    per_kind: dict[str, VarietyScore]  # one group per item kind (plain, short, mixed_fr_matrix, ...)
    overall: VarietyScore
    policy: AdoptionPolicy | None = None  # None on the code path
    model_status_counts: dict[str, int] = Field(default_factory=dict)  # one count per ModelStatus seen


class PolicyComparison(BaseModel):
    kind: Literal["self_test"] = "self_test"  # never a product result
    level: DataLevel | None
    model_calls: dict[str, int]  # one status per item that needed a consult
    code_only: DetectionReport
    reports: dict[str, DetectionReport]  # one per ADOPTION_POLICIES member


def detect(text: str, *, level: DataLevel | None = None, use_model: bool = True) -> Detection:
    """Detect the language and script of a text; a model is asked only when the code is not confident."""
    from modules.language import service
    return service.detect(text, level=level, use_model=use_model)


def build_decide_request(text: str, options: list[str], *, level: DataLevel | None = None,
                         deadline_s: float | None = None):
    """The exact `language.detect` request production sends to `inference.decide` (the benchmark builds its
    requests with this, so it measures what production sends). Returns an inference `DecideRequest`."""
    from modules.language import detection
    return detection.build_decide_request(text, options, level=level, deadline_s=deadline_s)


def probe_decide_request():
    """`build_decide_request` on the module's fixed probe: its fingerprint ties a threshold to this prompt."""
    from modules.language import detection
    return detection.probe_decide_request()


def normalize_arabic(text: str) -> str:
    """Strip diacritics and unify letter variants for search."""
    from modules.language import service
    return service.normalize_arabic(text)


def fact_tokens(text: str) -> list[str]:
    """Canonical forms of the facts in a text, e.g. "num:-10", "num:1500 TND", "id:TEST-A-07"."""
    from modules.language import service
    return service.fact_tokens(text)


def number_words_to_digits(text: str) -> str:
    """Each run of number words (French, written Arabic, derja) written in digits; the rest unchanged (#220).
    Code only. A lone "un", "une" or "واحد" stays a word."""
    from modules.language import numbers
    return numbers.number_words_to_digits(text)


def arabizi_to_arabic(text: str, *, level: DataLevel | None = None, refine: bool = False) -> Conversion:
    """Turn Tunisian Arabizi into Arabic script; facts are never altered."""
    from modules.language import service
    return service.arabizi_to_arabic(text, level=level, refine=refine)


def rewrite_reply(reply: str, language: LanguageCode, script: Script, *,
                  source_language: LanguageCode | None = None, source_script: Script | None = None,
                  level: DataLevel | None = None) -> Rewrite:
    """Rewrite a reply in the visitor's language and script; the original is kept unless every fact survives."""
    from modules.language import service
    return service.rewrite_reply(reply, language, script, source_language=source_language,
                                 source_script=source_script, level=level)


def evaluate_detection(items: list[LabelledText], *, use_model: bool = False,
                       level: DataLevel | None = None) -> DetectionReport:
    """Self-test accuracy of detection on labelled sentences; never a product result.

    `level` is the data level of the items: only synthetic or public text may be labelled `public`.
    """
    from modules.language import service
    return service.evaluate_detection(items, use_model=use_model, level=level)


def compare_adoption_policies(items: list[LabelledText], *, level: DataLevel | None = None) -> PolicyComparison:
    """Every adoption policy on the same model answers (one consult per item); never a product result.

    `level` is the data level of the items: only synthetic or public text may be labelled `public`.
    """
    from modules.language import service
    return service.compare_adoption_policies(items, level=level)


def select_adoption_policy(comparison: PolicyComparison) -> AdoptionPolicy:
    """The written decision rule: most correct among policies adding no confident error and losing no variety.

    `level` of the comparison is the level of its items: only synthetic or public text may be labelled `public`.
    """
    from modules.language import service
    return service.select_adoption_policy(comparison)


def health() -> ModuleHealth:
    return ModuleHealth(module="language", status="ok", db_schema=SCHEMA,
                        details={"functions": FUNCTIONS, "model_tasks": MODEL_TASKS})
