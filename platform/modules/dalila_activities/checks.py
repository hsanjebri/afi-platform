"""dalila_activities checks: the activity check and the neighbour check.

Pure code over the active confirmation's frozen snapshot and the vocabulary: no model call, no network call, no live row
is read, and the only outside read is `directory.lot_zone`. Nothing read from a document is put in an error message.
"""
from modules.dalila_activities import vocabulary as vocabulary_module
from modules.dalila_activities.contract import (
    NEIGHBOUR_LABELS, STATUS_LABELS, ActivityAnswer, ActivityRow, AdjacencyFinding, Citation, Confirmation,
    FindingWhy, NeighbourAnswer, NeighbourSource, Vocabulary, ZoneDirectory, _clean_activity,
)
from modules.dalila_activities.store import ActivityStore


def staleness(store: ActivityStore, vocab: Vocabulary, confirmation: Confirmation) -> str | None:
    """`document_changed` when a document version cited by the snapshot is no longer current or a current document
    version of the zone was read after the confirmation was made, else
    `vocabulary_changed` when the vocabulary fingerprint differs from the confirmed one, else `None`."""
    for document_id in sorted({row.document_id for row in store.snapshot(confirmation.id)}):
        document = store.get_document(document_id)
        if document is None or not document.current:
            return "document_changed"
    for document in store.list_documents(confirmation.zone_code):
        if document.current and document.last_read_at > confirmation.confirmed_at:
            return "document_changed"
    if vocab.fingerprint != confirmation.vocabulary_fingerprint:
        return "vocabulary_changed"
    return None


def citation_for(store: ActivityStore, row: ActivityRow) -> Citation:
    document = store.get_document(row.document_id)
    if document is None:
        raise LookupError("a snapshot row cites a document that is not stored")
    return Citation(zone_document_id=document.zone_document_id, document_id=document.id, file_name=document.file_name,
                    sha256=document.sha256, page=row.page, quote=row.quote)


def _labels(table, key: str) -> dict[str, str]:
    return dict(table.get(key) or STATUS_LABELS["not_confirmed"])


def _usable_confirmation(store: ActivityStore, vocab: Vocabulary,
                         zone_code: int) -> tuple[Confirmation | None, str, str | None]:
    """(confirmation, reason, stale_because): the confirmation is `None` unless it is active and current."""
    confirmation = store.active_confirmation(zone_code)
    if confirmation is None:
        return None, "zone_not_confirmed", None
    stale = staleness(store, vocab, confirmation)
    if stale is not None:
        return None, "confirmation_stale", stale
    return confirmation, "", None


def check_activity(store: ActivityStore, vocab: Vocabulary, zone_code: int, activity: str) -> ActivityAnswer:
    query = _clean_activity(activity)
    confirmation, reason, stale = _usable_confirmation(store, vocab, zone_code)
    if confirmation is None:
        return ActivityAnswer(zone_code=zone_code, query=query, answer="not_confirmed", reason=reason,
                              stale_because=stale, labels=_labels(STATUS_LABELS, "not_confirmed"))
    base = {"zone_code": zone_code, "query": query, "confirmation_id": confirmation.id,
            "confirmed_at": confirmation.confirmed_at}
    activity_id, candidates = vocabulary_module.resolve(vocab, query)
    if activity_id is None:
        why = "ambiguous_activity" if candidates else "activity_not_in_vocabulary"
        return ActivityAnswer(**base, answer="unknown", reason=why, candidates=candidates,
                              labels=_labels(STATUS_LABELS, "unknown"))
    rows = [r for r in store.snapshot(confirmation.id) if r.kind == "activity" and r.activity_id == activity_id]
    if not rows:
        return ActivityAnswer(**base, activity_id=activity_id, answer="unknown", reason="no_clause",
                              labels=_labels(STATUS_LABELS, "unknown"))
    statuses = {r.status for r in rows}
    if len(statuses) > 1:  # the confirmation refuses this; never pick a precedence if it happens anyway
        return ActivityAnswer(**base, activity_id=activity_id, answer="unknown", reason="conflicting_rows",
                              citations=[citation_for(store, r) for r in rows],
                              labels=_labels(STATUS_LABELS, "unknown"))
    status = rows[0].status
    return ActivityAnswer(
        **base, activity_id=activity_id, answer=status,
        conditions=[r.condition for r in rows if r.status == "conditional" and r.condition is not None],
        citations=[citation_for(store, r) for r in rows], labels=_labels(STATUS_LABELS, status))


def _partner(row: ActivityRow, activity_id: str) -> str | None:
    """The partner of `activity_id` in the pair rule: symmetric."""
    if row.activity_id == activity_id:
        return row.other_activity_id
    return row.activity_id


def check_neighbours(store: ActivityStore, vocab: Vocabulary, directory: ZoneDirectory, neighbours: NeighbourSource,
                     zone_code: int, lot_id: int, activity: str) -> NeighbourAnswer:
    query = _clean_activity(activity)
    base = {"zone_code": zone_code, "lot_id": lot_id, "query": query}

    def answer(kind: str, reason: str | None = None, **extra) -> NeighbourAnswer:
        return NeighbourAnswer(**base, answer=kind, reason=reason, labels=_labels(NEIGHBOUR_LABELS, kind), **extra)

    confirmation, reason, stale = _usable_confirmation(store, vocab, zone_code)
    if confirmation is None:
        return answer("not_confirmed", reason, stale_because=stale)
    known = {"confirmation_id": confirmation.id}
    activity_id, candidates = vocabulary_module.resolve(vocab, query)
    if activity_id is None:
        why = "ambiguous_activity" if candidates else "activity_not_in_vocabulary"
        return answer("undetermined", why, **known)
    known["activity_id"] = activity_id
    lot_zone = directory.lot_zone(lot_id)
    if lot_zone is None:
        return answer("undetermined", "lot_not_found", **known)
    if lot_zone != zone_code:
        return answer("undetermined", "lot_not_in_zone", **known)
    rules = [r for r in store.snapshot(confirmation.id)
             if r.kind == "adjacency" and activity_id in (r.activity_id, r.other_activity_id)]
    if not rules:
        return answer("no_rule", **known)

    fetched = False
    found: list | None = None

    def lot_neighbours():
        nonlocal fetched, found
        if not fetched:
            found, fetched = neighbours.neighbours(zone_code, lot_id), True
        return found

    findings: list[AdjacencyFinding] = []
    for row in rules:
        partner = _partner(row, activity_id)
        parts = {"row_id": row.id, "partner_activity_id": partner, "condition": row.condition,
                 "citation": citation_for(store, row)}
        why: FindingWhy | None = None
        lots: list[int] = []
        if row.status == "conditional":
            why = "conditional_rule"
        elif partner is None:
            why = "no_partner"
        else:
            around = lot_neighbours()
            if around is None:
                why = "neighbours_unavailable"
            else:
                lots = [n.lot_id for n in around if n.activity_id == partner]
                if not lots and any(n.activity_id is None for n in around):
                    why = "neighbour_unknown"
        if lots:
            findings.append(AdjacencyFinding(**parts, outcome="breach", neighbour_lot_ids=lots))
        elif why is not None:
            findings.append(AdjacencyFinding(**parts, outcome="not_evaluable", why=why))
        else:
            findings.append(AdjacencyFinding(**parts, outcome="clear"))

    checked = len(found) if found else 0
    if any(f.outcome == "breach" for f in findings):
        kind, reasons = "incompatible", []
    elif any(f.outcome == "not_evaluable" for f in findings):
        kind, reasons = "undetermined", sorted({f.why for f in findings if f.why is not None})
    else:
        kind, reasons = "compatible", []
    return answer(kind, None, findings=findings, reasons=reasons, neighbours_checked=checked, **known)
