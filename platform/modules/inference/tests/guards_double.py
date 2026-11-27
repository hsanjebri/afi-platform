"""In-memory stand-ins for the guards port, for tests. Fake values only.

`MemoryGuards` uses the real, pure functions of the guards contract for redaction and scanning, a
fixed-key HMAC for the digest, a list for the egress log and an in-memory map for pseudonyms (over
the known values plus the amount strings given to the constructor). It counts calls and has switches
to fail, hang or refuse at each step. `SpyGuards` also records every scanned text, in order.
Both import only `modules.guards.contract` and `modules.inference.*`.
"""
import hashlib
import hmac
import threading
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from modules.guards.contract import (
    EgressRecord,
    GuardsError,
    GuardsRefused,
    GuardsUnavailable,
    MappingNotFound,
    OutboundScan,
    OutboundScanRequest,
    Pseudonym,
    PseudonymiseRequest,
    PseudonymisedText,
    RedactionResult,
    redact_personal_data,
    scan_outbound,
)

TEST_KEY = b"test-only-digest-key"
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _suffix(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = _LETTERS[rem] + out
    return out


class MemoryGuards:
    """The guards port over memory. Switches are plain attributes a test sets before the call."""

    def __init__(self, amounts: tuple[str, ...] = ()) -> None:
        self.amounts = tuple(amounts)
        self.calls: dict[str, int] = defaultdict(int)
        self.records: list[EgressRecord] = []
        self.fail_with: type[GuardsError] = GuardsUnavailable  # what the fail_* switches raise
        self.fail_record = False
        self.fail_digest = False
        self.fail_pseudonymise = False
        self.fail_restore = False
        self.refuse_redact = False
        self.hang_scan_s = 0.0
        self.hang_redact_s = 0.0
        self.hang_record_s = 0.0
        self.hang_pseudonymise_s = 0.0
        self.hang_restore_s = 0.0
        self.scan_failure_codes: list[list[str]] = []  # reasons returned, in order, by the next scans
        self.release = threading.Event()  # set it to wake every hanging call (tests do, at the end)
        self._lock = threading.Lock()
        self._issues: dict[str, dict[str, str]] = {}

    def _count(self, name: str) -> None:
        with self._lock:
            self.calls[name] += 1

    def _hang(self, seconds: float) -> None:
        if seconds > 0:
            self.release.wait(seconds)

    def redact(self, text: str, known_names: list[str]) -> RedactionResult:
        self._count("redact")
        self._hang(self.hang_redact_s)
        if self.refuse_redact:
            raise GuardsRefused("refused")
        return redact_personal_data(text, known_names)

    def scan(self, request: OutboundScanRequest) -> OutboundScan:
        self._count("scan")
        self._hang(self.hang_scan_s)
        real = scan_outbound(request)
        with self._lock:
            forced = self.scan_failure_codes.pop(0) if self.scan_failure_codes else None
        if forced is not None:
            return OutboundScan(allowed=False, level=real.level, findings=real.findings, reasons=forced)
        return real

    def pseudonymise(self, request: PseudonymiseRequest) -> PseudonymisedText:
        self._count("pseudonymise")
        self._hang(self.hang_pseudonymise_s)
        if self.fail_pseudonymise:
            raise self.fail_with("failed")
        groups = (("bidder", "BIDDER", request.known_bidders), ("person", "PERSON", request.known_persons),
                  ("reference", "REF", request.known_references), ("amount", "AMOUNT", list(self.amounts)))
        text, pseudonyms, originals = request.text, [], {}
        for kind, prefix, values in groups:
            for index, value in enumerate(sorted(set(v for v in values if v), key=len, reverse=True)):
                if value not in text:
                    continue
                placeholder = f"[{prefix}_{_suffix(index)}]"
                text = text.replace(value, placeholder)
                pseudonyms.append(Pseudonym(placeholder=placeholder, kind=kind))
                originals[placeholder] = value
        issue_id = str(uuid.uuid4())
        with self._lock:
            self._issues[issue_id] = originals
        mapping_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "mapping/" + request.scope))
        return PseudonymisedText(text=text, mapping_id=mapping_id, issue_id=issue_id, pseudonyms=pseudonyms)

    def restore(self, text: str, issued: PseudonymisedText) -> str:
        self._count("restore")
        self._hang(self.hang_restore_s)
        if self.fail_restore:
            raise self.fail_with("failed")
        with self._lock:
            originals = self._issues.get(issued.issue_id)
        if originals is None:
            raise MappingNotFound("unknown issue")
        for pseudonym in issued.pseudonyms:
            text = text.replace(pseudonym.placeholder, originals[pseudonym.placeholder])
        return text

    def digest(self, payload: str) -> str:
        self._count("digest")
        if self.fail_digest:
            raise self.fail_with("failed")
        return hmac.new(TEST_KEY, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def record(self, record: EgressRecord) -> EgressRecord:
        self._count("record")
        self._hang(self.hang_record_s)
        if self.fail_record:
            raise self.fail_with("failed")
        stored = record.model_copy(update={"id": str(uuid.uuid4()), "at": record.at or datetime.now(timezone.utc)})
        with self._lock:
            self.records.append(stored)
        return stored


class SpyGuards(MemoryGuards):
    """`MemoryGuards` that also records every scanned text, every redaction input and every restore."""

    def __init__(self, amounts: tuple[str, ...] = ()) -> None:
        super().__init__(amounts)
        self.scanned: list[str] = []
        self.scan_requests: list[OutboundScanRequest] = []
        self.redacted: list[str] = []
        self.restored: list[tuple[str, str]] = []  # (text given, issue id)
        self.events: list[str] = []  # call names in order, for "before the send" checks

    def redact(self, text: str, known_names: list[str]) -> RedactionResult:
        self.redacted.append(text)
        self.events.append("redact")
        return super().redact(text, known_names)

    def scan(self, request: OutboundScanRequest) -> OutboundScan:
        self.scanned.append(request.text)
        self.scan_requests.append(request)
        self.events.append("scan")
        return super().scan(request)

    def restore(self, text: str, issued: PseudonymisedText) -> str:
        self.restored.append((text, issued.issue_id))
        self.events.append("restore")
        return super().restore(text, issued)

    def record(self, record: EgressRecord) -> EgressRecord:
        self.events.append("record")
        return super().record(record)
