"""The reviewed snapshot of an internal rule: every field counts, whitespace does not."""
import copy
from datetime import UTC, date, datetime

from modules.proc_legal.contract import AmendmentLink, InternalNote
from modules.proc_rules.fingerprint_internal import internal_fingerprint

HASH_A = "a" * 64
HASH_B = "b" * 64

ENTRY = {"id": "regle_interne_fictive", "kind": "internal", "source": "Note fictive (invente)", "days": 15,
         "status": "inactive_until_afi_note", "internal_note": "note-fictive-1", "related_text": "texte-fictif"}


def note(**kw):
    base = dict(note_id="note-fictive-1", title="Note fictive", received_on=date(2026, 11, 20), text_hash=HASH_A,
                recorded_by="legal.admin", recorded_at=datetime(2026, 11, 20, tzinfo=UTC), revision=2)
    return InternalNote(**{**base, **kw})


def link(**kw):
    base = dict(text_id="texte-fictif", from_version="v1", to_version="v2", kind="amends", recorded_by="legal.admin")
    return AmendmentLink(**{**base, **kw})


def fp(entry=ENTRY, n=None, links=()):
    return internal_fingerprint(entry, n if n is not None else note(), links)


def test_hash_is_stable_and_hex():
    assert fp() == fp() and len(fp()) == 64


def test_each_rule_value_changes_the_hash():
    base = fp()
    for key, value in (("days", 16), ("source", "Autre source"), ("status", "active"), ("kind", "contractual"),
                       ("internal_note", "note-fictive-2"), ("trigger", "sent_for_evaluation")):
        changed = copy.deepcopy(ENTRY) | {key: value}
        assert fp(changed) != base, key


def test_each_note_field_changes_the_hash():
    base = fp()
    assert fp(n=note(text_hash=HASH_B)) != base                  # the note text changed
    assert fp(n=note(received_on=date(2026, 11, 21))) != base    # a newer receipt
    assert fp(n=note(received_on=None, text_hash=None)) != base  # not received (awaiting)


def test_amendment_links_change_the_hash():
    base = fp()
    one = fp(links=[link()])
    assert one != base
    assert fp(links=[link(), link(to_version="v3")]) != one
    assert fp(links=[link(kind="repeals")]) != one


def test_whitespace_only_edits_change_nothing():
    spaced = copy.deepcopy(ENTRY) | {"source": "  Note   fictive\n(invente) "}
    assert fp(spaced) == fp(ENTRY | {"source": "Note fictive (invente)"})
    assert fp(links=[link(), link(to_version="v3")]) == fp(links=[link(to_version="v3"), link()])  # order is irrelevant
