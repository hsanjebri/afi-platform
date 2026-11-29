"""The night run, one function per step.

Order of every call: flush the audit outbox, purge expired evidence, check the date, take the claim. Then
stage the proposals, evaluate with the staged set visible to the matcher only, and promote or reject.
A synonym is never understood by visitors until it is `published`.
"""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from modules.dalila_learning import candidate, store
from modules.dalila_learning.contract import (
    EVIDENCE_RETENTION_DAYS,
    PROBE_MIN_ITEMS,
    TUNIS,
    ClaimLost,
    MappingProbe,
    MappingScore,
    NightReport,
    ProbeUnavailable,
)
from modules.dalila_learning.settings import get_learning_settings

log = logging.getLogger("dalila_learning")


def _now(now: datetime | None) -> datetime:
    zone = ZoneInfo(TUNIS)
    now = now or datetime.now(zone)
    return (now.replace(tzinfo=zone) if now.tzinfo is None else now).astimezone(zone)


def flush_outbox() -> int:
    """Audit every decision not yet audited, whatever its date; a failed audit stays in the outbox."""
    from modules.audit import contract as audit
    current = store.store()
    pending = current.unaudited()
    if not pending:
        return 0
    keys = {f"dalila_learning.{d.id}": d for d in pending}
    try:
        present = audit.existing_keys(list(keys))
    except Exception as exc:
        log.warning("audit lookup failed: %s", type(exc).__name__)
        return 0
    done: list[int] = []
    for key, d in keys.items():
        if key not in present:
            event = audit.AuditEvent(
                dedupe_key=key, at=d.at, actor=d.by, actor_kind="user" if d.kind == "withdrawn" else "system",
                module="dalila_learning", action=f"dalila_learning.synonym_{d.kind}", target=f"synonym:{d.term}",
                details={"term": d.term, "concept_iri": d.concept_iri, "conversations": d.conversations,
                         "dates": d.dates, "reason": d.reason})
            try:
                audit.record(event)
            except Exception as exc:  # the decision stays in the outbox and is retried by the next call
                log.warning("audit record failed: %s", type(exc).__name__)
                continue
        done.append(d.id)
    if done:
        current.mark_audited(done)
    return len(done)


def _live_labels() -> tuple[dict[str, str], set[str]]:
    from modules.dalila_ontology import contract as ontology
    labels: dict[str, str] = {}
    iris: set[str] = set()
    for item in ontology.concepts():
        iris.add(item.iri)
        for text in [*item.pref_labels.values(), *(alt.text for alt in item.alt_labels)]:
            labels.setdefault(ontology.normalize_label(text), item.iri)
    return labels, iris


def _proposals(room: int) -> list[store.Candidate]:
    current = store.store()
    labels, iris = _live_labels()
    counts = current.counts(current.evidence_terms())
    rows = candidate.propose(counts, published=current.published(), live_labels=labels,
                             settings=get_learning_settings(), known_concepts=iris,
                             excluded=current.known_terms())
    return rows[:room]


def _report(today: date, state: str, *, published=0, rejected=0, staged=0, reason=None, token=None) -> NightReport:
    return NightReport(date=today, state=state, published=published, rejected=rejected, staged=staged,
                       deferred_reason=reason, token=token)


def run_night(*, evaluator: MappingProbe, on_date: date | None, now: datetime | None) -> NightReport:
    moment = _now(now)
    today = on_date or moment.date()
    current = store.store()
    flush_outbox()
    current.purge_evidence(today - timedelta(days=EVIDENCE_RETENTION_DAYS))
    existing = current.get_run(today)
    if existing is not None and existing.state == "completed":
        return _report(today, "already_completed", published=existing.published, rejected=existing.rejected,
                       staged=existing.staged)
    token = current.claim(today)
    try:
        report = _night(evaluator, current, today, token, moment, existing)
    except ClaimLost:
        log.warning("night run lost its claim")
        return _report(today, "deferred", reason="claim_lost", token=token)
    flush_outbox()
    return report


def _night(evaluator: MappingProbe, current, today: date, token: int, moment: datetime, existing) -> NightReport:
    if existing is not None and existing.baseline.snapshot:
        run_id, baseline = existing.id, existing.baseline    # resume: baseline and staged set were persisted
        current.adopt_run(run_id, token)
    else:
        try:
            baseline = evaluator.baseline()
        except ProbeUnavailable:
            return _report(today, "deferred", reason="probe_unavailable", token=token)
        if baseline.total < PROBE_MIN_ITEMS or not any(baseline.snapshot):
            return _report(today, "deferred", reason="probe_empty", token=token)
        try:
            room = max(0, get_learning_settings().max_publications - current.count_published(today))
            rows = _proposals(room)
        except Exception as exc:  # no ontology, no collision check: nothing is staged
            log.warning("night proposals unavailable: %s", type(exc).__name__)
            return _report(today, "deferred", reason="ontology_unavailable", token=token)
        run_id = current.save_run(today, token, baseline, moment)
        current.stage(run_id, token, today, rows, moment)
    try:
        after = evaluator.score(baseline.snapshot, staged_run=run_id)
    except ProbeUnavailable:
        current.defer_run(run_id, token, "probe_unavailable", moment)
        return _report(today, "deferred", reason="probe_unavailable", token=token)
    return _settle(current, today, token, moment, run_id, baseline, after)


def _settle(current, today, token, moment, run_id, baseline: MappingScore, after: MappingScore) -> NightReport:
    if after.unchanged < baseline.unchanged:
        rejected = current.reject(run_id, token, "probe_regression", moment)
        current.complete_run(run_id, token, 0, len(rejected), moment)
        return _report(today, "completed", rejected=len(rejected), staged=len(rejected), token=token)
    published = current.promote(run_id, token, today, get_learning_settings().max_publications, moment)
    current.complete_run(run_id, token, len(published), 0, moment)
    return _report(today, "completed", published=len(published), staged=len(published), token=token)
