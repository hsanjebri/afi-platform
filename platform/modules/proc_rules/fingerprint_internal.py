"""The snapshot of an internal rule that a person reviews, and its fingerprint.

Not `yaml_catalogue.fingerprint`: that one strips the status and ignores the note. This one covers every value of
the rule (status included), its kind, the internal note it cites (id, whether it was received, when, and the hash
of its text) and the amendment links of the corpus text the note relates to. Whitespace-only edits change nothing;
any other change makes a stored validation stale (the rule then reads `review_needed`, never active).
"""
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from modules.proc_legal import contract as legal


@dataclass(frozen=True)
class InternalSnapshot:
    rule_id: str
    kind: str
    fingerprint: str
    note_id: str | None
    note_status: str          # "none" (no note cited), "unknown", "awaiting", "received"
    note_hash: str | None
    note_received_on: str | None
    links: tuple[tuple[str, str, str, str], ...]


def _normalise(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, dict):
        return {str(k): _normalise(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalise(v) for v in value]
    return value


def internal_fingerprint(entry: dict[str, Any], note: "legal.InternalNote | None",
                         links: "list[legal.AmendmentLink] | tuple[()]" = ()) -> str:
    body = {
        "rule": _normalise(entry),
        "kind": entry.get("kind") if isinstance(entry.get("kind"), str) else None,
        "note": None if entry.get("internal_note") is None else {
            "id": entry.get("internal_note"),
            "received": bool(note is not None and note.status == "received"),
            "received_on": note.received_on.isoformat() if note is not None and note.received_on else None,
            "hash": note.text_hash if note is not None else None,
        },
        "links": sorted([l.text_id, l.from_version, l.to_version, l.kind] for l in links),
    }
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def read_snapshot(rule_id: str, entry: dict[str, Any]) -> InternalSnapshot:
    """Read the note and the links from the corpus module and fingerprint them with the rule. Exceptions from the
    corpus propagate: the caller fails closed."""
    note_id = entry.get("internal_note") if isinstance(entry.get("internal_note"), str) else None
    note = legal.get_internal_note(note_id) if note_id else None
    related = entry.get("related_text")
    links = legal.list_amendments(related) if isinstance(related, str) and related else []
    if note_id is None:
        status = "none"
    elif note is None:
        status = "unknown"
    else:
        status = note.status or "awaiting"
    kind = entry.get("kind") if isinstance(entry.get("kind"), str) else "contractual"
    return InternalSnapshot(
        rule_id=rule_id, kind=kind, fingerprint=internal_fingerprint(entry, note, links), note_id=note_id,
        note_status=status, note_hash=note.text_hash if note else None,
        note_received_on=note.received_on.isoformat() if note and note.received_on else None,
        links=tuple(sorted((l.text_id, l.from_version, l.to_version, l.kind) for l in links)))
