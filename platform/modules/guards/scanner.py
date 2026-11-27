"""Outbound scanner and personal-data redaction: pure code over the detectors, no model.

The scanner can only raise the declared level, never lower it. Every failure is a refusal with a
reason code. No message, reason or exception carries a text or a known value.
"""

from collections.abc import Iterable

from kernel.data_levels import UNLABELLED_LEVEL, DataLevel, clearance_allows, highest_level
from modules.guards import detectors
from modules.guards.contract import (
    MAX_KNOWN_VALUE_CHARS,
    MAX_KNOWN_VALUES,
    MAX_MATCH_CANDIDATES,
    MAX_REDACTION_PASSES,
    MAX_TEXT_CHARS,
    GuardsRefused,
    OutboundScan,
    OutboundScanRequest,
    PersonalDataKind,
    RedactionResult,
    RefusalReason,
    ScanFinding,
)
from modules.guards.detectors import (
    CONFIDENTIAL_KINDS,
    FINDING_ORDER,
    PERSONAL_KINDS,
    Detection,
    TooComplex,
)

__all__ = ["scan", "redact"]

_TOKENS = {
    "cin": "[CIN]", "rne": "[RNE]", "phone": "[PHONE]", "email": "[EMAIL]", "person_name": "[NAME]",
}
_COUNT_KIND: dict[str, PersonalDataKind] = {
    "cin": "cin", "rne": "rne", "phone": "phone", "email": "email", "person_name": "name",
}


def _values_within_limits(*lists: Iterable[str]) -> bool:
    for values in lists:
        values = list(values)
        if len(values) > MAX_KNOWN_VALUES or any(len(v) > MAX_KNOWN_VALUE_CHARS for v in values):
            return False
    return True


def _refusal(level: DataLevel | None, reason: RefusalReason) -> OutboundScan:
    return OutboundScan(allowed=False, level=highest_level([level, UNLABELLED_LEVEL]), reasons=[reason])


def scan(request: OutboundScanRequest) -> OutboundScan:
    """Decide whether the text may go to a model of the request's clearance; never raises."""
    refusal: RefusalReason | None = None
    result: OutboundScan | None = None
    try:
        if len(request.text) > MAX_TEXT_CHARS:
            refusal = "input_too_large"
        elif not _values_within_limits(
            request.known_bidders, request.known_names, request.confidential_document_ids
        ):
            refusal = "known_values_over_limit"
        else:
            known = {
                "bidder_name": request.known_bidders,
                "person_name": request.known_names,
                "confidential_document_id": request.confidential_document_ids,
            }
            try:
                found = detectors.detect(request.text, known=known, max_candidates=MAX_MATCH_CANDIDATES)
            except TooComplex:
                found = None
                refusal = "input_too_complex"
            if found is not None:
                result = _decide(request, found)
    except Exception:  # noqa: BLE001 - any failure is a refusal; nothing about the input is kept
        result = None
        refusal = "scanner_error"
    if result is not None:
        return result
    return _refusal(request.level, refusal or "scanner_error")


def _decide(request: OutboundScanRequest, found: list[Detection]) -> OutboundScan:
    spans = detectors.resolve(found, FINDING_ORDER)
    personal = any(d.kind in PERSONAL_KINDS for d in spans)
    levels: list[DataLevel | None] = [request.level]
    levels.extend("personal" if d.kind in PERSONAL_KINDS else "confidential" for d in spans)
    level = highest_level(levels)
    allowed = clearance_allows(request.clearance, level)
    reasons: list[RefusalReason] = []
    if personal:
        reasons.append("personal_data_found")
    if not allowed:
        reasons.append("level_above_clearance")
    findings = [ScanFinding(kind=d.kind, start=d.start, end=d.end) for d in spans]
    return OutboundScan(allowed=allowed, level=level, findings=findings, reasons=reasons)


def redact(text: str, known_names: list[str] | None = None) -> RedactionResult:
    """Replace personal data by tokens, re-scanning the output; refuses when it does not converge."""
    names = list(known_names or [])
    failed = False
    result: RedactionResult | None = None
    if len(text) > MAX_TEXT_CHARS or not _values_within_limits(names):
        failed = True
    else:
        try:
            result = _redact(text, names)
        except Exception:  # noqa: BLE001 - TooComplex and internal errors alike: refuse
            failed = True
    if failed or result is None:
        raise GuardsRefused("redaction refused")
    return result


def _redact(text: str, names: list[str]) -> RedactionResult | None:
    removed: dict[PersonalDataKind, int] = {}
    known = {"person_name": names}
    for _ in range(MAX_REDACTION_PASSES):
        found = detectors.detect(
            text, known=known, pattern_kinds=PERSONAL_KINDS, max_candidates=MAX_MATCH_CANDIDATES
        )
        spans = [d for d in detectors.resolve(found, FINDING_ORDER) if d.kind not in CONFIDENTIAL_KINDS]
        if not spans:
            return RedactionResult(text=text, removed=removed)
        parts: list[str] = []
        pos = 0
        for d in spans:
            parts.append(text[pos : d.start])
            parts.append(_TOKENS[d.kind])
            pos = d.end
            count_kind = _COUNT_KIND[d.kind]
            removed[count_kind] = removed.get(count_kind, 0) + 1
        parts.append(text[pos:])
        text = "".join(parts)
    return None
