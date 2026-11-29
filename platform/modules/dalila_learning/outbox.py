"""dalila_learning audit outbox: decision builders and the flush that replays unaudited decisions.

Every decision is stored with its state change and flagged `audited = False`; `flush` writes each one to the audit
trail through `modules.audit.contract` with its dedupe key, then marks it audited. A failure leaves the decision
unaudited for the next call. A decision's `target` is the term (the store settles by it); the audit target of a
synonym decision is `synonym:<id>` so that no rejected term and no conversation reference reaches the trail.
Only a published (or withdrawn) term appears in `details`.
"""
import logging
from collections.abc import Callable
from datetime import datetime

from modules.audit import contract as audit
from modules.dalila_learning.contract import NightReport, Synonym
from modules.dalila_learning.store import Decision, LearningStore

MODULE = "dalila_learning"
NIGHT_ACTOR = "dalila_learning.night"
ACTION_PUBLISHED = "dalila_learning.synonym.published"
ACTION_REJECTED = "dalila_learning.synonym.rejected"
ACTION_WITHDRAWN = "dalila_learning.synonym.withdrawn"
ACTION_NIGHT_RUN = "dalila_learning.night_run"
SYNONYM_ACTIONS = frozenset({ACTION_PUBLISHED, ACTION_REJECTED, ACTION_WITHDRAWN})

logger = logging.getLogger(__name__)


def _evidence(s: Synonym) -> dict:
    return {"concept": s.concept.key, "conversations": s.conversations, "dates": s.dates,
            "consistency": s.consistency}


def published(s: Synonym, at: datetime) -> Decision:
    return Decision(action=ACTION_PUBLISHED, at=at, actor=NIGHT_ACTOR, actor_kind="system",
                    dedupe_key=f"{MODULE}:published:{s.id}", target=s.term,
                    details={"term": s.term, **_evidence(s)})


def rejected(s: Synonym, at: datetime) -> Decision:
    """The rejected term is not copied into the details: only the reason and the counts."""
    return Decision(action=ACTION_REJECTED, at=at, actor=NIGHT_ACTOR, actor_kind="system",
                    dedupe_key=f"{MODULE}:rejected:{s.id}", target=s.term,
                    details={**_evidence(s), "reason": s.reason or ""})


def withdrawn(s: Synonym, by: str, at: datetime) -> Decision:
    return Decision(action=ACTION_WITHDRAWN, at=at, actor=by, actor_kind="user",
                    dedupe_key=f"{MODULE}:withdrawn:{s.id}", target=s.term,
                    details={"term": s.term, **_evidence(s)})


def night_run(report: NightReport, at: datetime, baseline: str | None = None,
              after: str | None = None) -> Decision:
    details: dict = {"status": report.status, "published": report.published, "rejected": report.rejected,
                     "deferred": report.deferred, "purged": report.purged, "reason": dict(report.reasons)}
    if baseline is not None:
        details["baseline"] = baseline
    if after is not None:
        details["after"] = after
    return Decision(action=ACTION_NIGHT_RUN, at=at, actor=NIGHT_ACTOR, actor_kind="system",
                    dedupe_key=f"{MODULE}:night_run:{report.run_date}", target=f"night_run:{report.run_date}",
                    details=details)


def _event(decision: Decision) -> audit.AuditEvent:
    target = decision.target
    if decision.action in SYNONYM_ACTIONS:
        target = f"synonym:{decision.dedupe_key.rsplit(':', 1)[-1]}"
    return audit.AuditEvent(dedupe_key=decision.dedupe_key, at=decision.at, actor=decision.actor,
                            actor_kind=decision.actor_kind, module=MODULE, action=decision.action,
                            target=target, details=dict(decision.details))


def flush(store: LearningStore, record: Callable[[audit.AuditEvent], object] = audit.record) -> tuple[int, int]:
    """Replays every unaudited decision, any date, in id order. Returns (audited, failed); never raises."""
    done = failed = 0
    try:
        pending = sorted(store.unaudited_decisions(), key=lambda d: d.id or 0)
    except Exception as e:
        logger.warning("audit outbox unreadable: error=%s", type(e).__name__)
        return 0, 0
    for decision in pending:
        try:
            record(_event(decision))
            if decision.id is not None:
                store.mark_audited(decision.id)
            done += 1
        except Exception as e:  # the message can carry store text: log the class only
            failed += 1
            logger.warning("audit outbox replay failed: action=%s dedupe_key=%s error=%s",
                           decision.action, decision.dedupe_key, type(e).__name__)
    return done, failed
