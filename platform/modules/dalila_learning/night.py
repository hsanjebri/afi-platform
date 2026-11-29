"""dalila_learning night run: stage, evaluate, promote, under one fenced claim. No model is called.

Every call flushes the audit outbox, purges expired evidence, checks the Tunis date and only then claims. Candidates
are computed in code from the store's evidence, checked one by one (first failure wins), staged with the baseline
score persisted, scored again with this run's staged rows visible, then promoted or rejected. A crash resumes from
the persisted baseline and the staged rows. Visitors never see a staged synonym (lookup reads `published` only).
"""
import dataclasses
import hashlib
import logging
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from fractions import Fraction

from modules.dalila_learning import outbox, service, terms
from modules.dalila_learning.contract import ConceptRef, EvaluationPort, Fenced, NightReport, Synonym
from modules.dalila_learning.settings import DalilaLearningSettings, get_dalila_learning_settings
from modules.dalila_learning.store import Claim, Decision, LearningStore, NewRecord, TermEvidence, store as default_store

logger = logging.getLogger(__name__)

PASS, REJECT, DEFER = "pass", "reject", "defer"


@dataclass(frozen=True)
class Candidate:
    term: str
    concept: ConceptRef
    conversations: int
    dates: int
    total: int

    @property
    def consistency(self) -> str:
        return f"{self.conversations}/{self.total}"


@dataclass(frozen=True)
class Verdict:
    status: str                        # pass | reject | defer
    reason: str | None = None


# -- ports (defaults read the contracts of dalila_tools and dalila_ontology)

def _default_labels() -> dict[ConceptRef, list[str]]:
    """The labels of every governorate and zone that holds a lot, as the conversation shows them."""
    from modules.dalila_tools import contract as tools
    labels: dict[ConceptRef, list[str]] = {}
    names = tools.governorate_names()
    for group in tools.group_lots(by="governorate").groups:
        if group.key is None or group.lot_count == 0:
            continue
        name = names.get(group.key)
        fr, ar = (name.name_fr, name.name_ar) if name else (f"Gouvernorat {group.key}", f"ولاية {group.key}")
        labels[ConceptRef(kind="governorate", code=group.key)] = [fr, ar]
    for group in tools.group_lots(by="zone").groups:
        if group.key is None or group.lot_count == 0:
            continue
        fr = group.zone_name_fr or group.zone_name_ar or f"Zone {group.key}"
        ar = group.zone_name_ar or group.zone_name_fr or f"منطقة {group.key}"
        labels[ConceptRef(kind="zone", code=group.key)] = [fr, ar]
    return labels


def _default_ontology_match(term: str) -> list[str]:
    from modules.dalila_ontology import contract as ontology
    return [match.iri for match in ontology.match_label(term)]


def _default_zone_iri(code: int) -> str | None:
    from modules.dalila_ontology import contract as ontology
    for concept in ontology.concepts():
        if concept.kind == "individual" and concept.zone_code == code:
            return concept.iri
    return None


@dataclass(frozen=True)
class NightPorts:
    labels: Callable[[], Mapping[ConceptRef, list[str]]] = _default_labels
    ontology_match: Callable[[str], list[str]] = _default_ontology_match
    zone_iri: Callable[[int], str | None] = _default_zone_iri


# -- pure functions

def candidates(term_evidence: Collection[TermEvidence], settings: DalilaLearningSettings,
               skip: Callable[[str, ConceptRef], bool] | None = None) -> list[Candidate]:
    """Terms with enough evidence for their leading concept, ordered by conversations descending then term.

    Enough: at least `min_conversations` distinct conversations on at least `min_dates` Tunis dates, and their share
    of the distinct conversations of the term across all concepts at least `min_consistency`. A tie for the lead is
    not enough. `skip(term, concept)` drops a term already handled (blocked, live, rejected for that concept)."""
    minimum = Fraction(str(settings.min_consistency))
    found: list[Candidate] = []
    for item in term_evidence:
        if not item.by_concept or item.total_conversations <= 0:
            continue
        ranked = sorted(item.by_concept.items(), key=lambda pair: -pair[1].conversations)
        concept, evidence = ranked[0]
        if len(ranked) > 1 and ranked[1][1].conversations == evidence.conversations:
            continue
        if evidence.conversations < settings.min_conversations or evidence.dates < settings.min_dates:
            continue
        if Fraction(evidence.conversations, item.total_conversations) < minimum:
            continue
        if skip is not None and skip(item.term, concept):
            continue
        found.append(Candidate(item.term, concept, evidence.conversations, evidence.dates, item.total_conversations))
    return sorted(found, key=lambda c: (-c.conversations, c.term))


def label_index(labels: Mapping[ConceptRef, Collection[str]]) -> dict[str, set[ConceptRef]]:
    """Normalized label to the concepts that carry it."""
    index: dict[str, set[ConceptRef]] = {}
    for concept, names in labels.items():
        for name in names:
            normal = terms.normalize_term(name)
            if normal:
                index.setdefault(normal, set()).add(concept)
    return index


def probe(view: Mapping[str, ConceptRef], labels: Mapping[ConceptRef, Collection[str]]) -> set[str]:
    """The matcher probe, as the conversation resolves a typed word (a label first, then a synonym).

    Returns the normalized words that do not resolve to exactly their own concept: a label that resolves to another
    concept or to two, a synonym that resolves to another concept or to two. Empty means the view is sound."""
    index = label_index(labels)

    def resolve(word: str) -> set[ConceptRef]:
        if word in index:
            return index[word]
        return {view[word]} if word in view else set()

    failing: set[str] = set()
    for concept, names in labels.items():
        for name in names:
            normal = terms.normalize_term(name)
            if normal and resolve(normal) != {concept}:
                failing.add(normal)
    for word, concept in view.items():
        if resolve(word) != {concept}:
            failing.add(word)
    return failing


def check(candidate: Candidate, *, labels: Mapping[ConceptRef, Collection[str]] | None,
          view: Mapping[str, ConceptRef], ports: NightPorts,
          probe_fn: Callable[[Mapping[str, ConceptRef], Mapping[ConceptRef, Collection[str]]], set[str]] = probe,
          ) -> Verdict:
    """The checks of one candidate, first failure wins. `labels` is None when the labels are unavailable."""
    term, concept = candidate.term, candidate.concept
    if terms.normalize_term(term) != term or terms.bounds_problem(term):
        return Verdict(REJECT, "bounds")
    problem = terms.guards_problem(term)
    if problem:
        return Verdict(REJECT, problem)
    if labels is None:
        return Verdict(DEFER, "labels_unavailable")
    owners = label_index(labels).get(term, set())
    if concept in owners:
        return Verdict(REJECT, "already_a_label")
    if owners:
        return Verdict(REJECT, "label_collision")
    other = view.get(term)
    if other is not None:
        return Verdict(REJECT, "synonym_collision")
    try:
        iris = ports.ontology_match(term)
        own_iri = ports.zone_iri(concept.code) if iris and concept.kind == "zone" else None
    except Exception:
        return Verdict(DEFER, "ontology_unavailable")
    if any(iri != own_iri for iri in iris):
        return Verdict(REJECT, "ontology_collision")
    try:
        before = probe_fn(view, labels)
        after = probe_fn({**view, term: concept}, labels)
    except Exception:
        return Verdict(DEFER, "labels_unavailable")
    if after - before:
        return Verdict(REJECT, "probe_regressed")
    return Verdict(PASS)


# -- the run

def _fraction_text(value: Fraction) -> str:
    return f"{value.numerator}/{value.denominator}"


def _tunis_date(moment: datetime) -> date:
    return moment.astimezone(service.TUNIS).date()


def _score(evaluate: EvaluationPort, view: Mapping[str, ConceptRef]) -> Fraction | None:
    """The evaluator's score, None when it cannot run (it returns None or raises)."""
    try:
        value = evaluate(dict(view))
    except Exception as e:
        logger.warning("night evaluation could not run: error=%s", type(e).__name__)
        return None
    return value if isinstance(value, Fraction) else None


def _rejection_decision(candidate: Candidate, reason: str, run_date: date, at: datetime) -> Decision:
    """A rejection has no row id before it is stored, so its key is a digest of what it decides."""
    ref = hashlib.sha256(f"{candidate.term}|{candidate.concept.key}|{run_date}".encode()).hexdigest()[:16]
    synonym = Synonym(id=0, term=candidate.term, concept=candidate.concept, status="rejected", reason=reason,
                      conversations=candidate.conversations, dates=candidate.dates,
                      consistency=candidate.consistency, run_date=run_date, decided_at=at)
    return dataclasses.replace(outbox.rejected(synonym, at), dedupe_key=f"{outbox.MODULE}:rejected:{ref}")


@dataclass
class _Tally:
    published: int = 0
    rejected: int = 0
    deferred: int = 0
    reasons: dict[str, int] = field(default_factory=dict)

    def reason(self, code: str, count: int = 1) -> None:
        self.reasons[code] = self.reasons.get(code, 0) + count


def run_night(*, evaluate: EvaluationPort, now: datetime | None = None, ports: NightPorts | None = None,
              store: LearningStore | None = None) -> NightReport:
    """The nightly run. `evaluate` is required: it scores a synonym view, None means it cannot run (the night defers)."""
    settings = get_dalila_learning_settings()
    learning = store if store is not None else default_store()
    ports = ports if ports is not None else NightPorts()
    moment = now if now is not None else service._now()
    run_date = _tunis_date(moment)

    audited = outbox.flush(learning)[0]                                                          # 1
    purged = learning.purge_evidence(moment - timedelta(days=settings.retention_days))           # 2

    def report(status: str, tally: _Tally | None = None) -> NightReport:
        tally = tally or _Tally()
        return NightReport(run_date=run_date, status=status, published=tally.published, rejected=tally.rejected,  # type: ignore[arg-type]
                           deferred=tally.deferred, purged=purged, audited=audited, reasons=dict(tally.reasons))

    def already_ran(stored: str) -> NightReport:
        return NightReport.model_validate(stored).model_copy(
            update={"status": "already_ran", "purged": purged, "audited": audited})

    stored = learning.completed_report(run_date)                                                 # 3
    if stored is not None:
        return already_ran(stored)

    claim = learning.claim(run_date, moment, timedelta(minutes=settings.stale_run_minutes))      # 4
    if claim is None:
        return report("skipped_running")
    try:
        stored = learning.completed_report(run_date)       # another run may have completed the date since step 3
    except Exception:
        stored = None
        learning.release(claim)
        raise
    if stored is not None:
        learning.release(claim)
        return already_ran(stored)

    tally = _Tally()
    try:
        return _run(learning, claim, settings, ports, evaluate, moment, run_date, tally, report)
    except Fenced:
        logger.warning("night run fenced: another run took over the claim")
        return report("failed", _only(tally, "fenced"))
    except Exception as e:
        logger.warning("night run failed: error=%s", type(e).__name__)
        for close in (lambda: learning.finish(claim, "failed", "{}", moment), lambda: learning.release(claim)):
            try:
                close()
            except Exception:
                pass                                               # fenced or store down: the stale rule recovers
        return report("failed", _only(tally, "error"))


def _only(tally: _Tally, code: str) -> _Tally:
    failed = _Tally(published=tally.published, rejected=tally.rejected, deferred=tally.deferred,
                    reasons=dict(tally.reasons))
    failed.reason(code)
    return failed


def _run(learning: LearningStore, claim: Claim, settings: DalilaLearningSettings, ports: NightPorts,
         evaluate: EvaluationPort, moment: datetime, run_date: date, tally: _Tally,
         report: Callable[..., NightReport]) -> NightReport:
    def defer(code: str) -> NightReport:
        tally.reason(code)
        result = report("deferred", tally)
        learning.finish(claim, "deferred", result.model_dump_json(), moment)
        learning.release(claim)
        return result

    published_view = {term: record.concept for term, record in learning.published().items()}
    baseline_text = learning.adopt_staged(claim)                                                 # 5
    resumed = bool(learning.staged_view(claim))
    if not resumed:
        baseline = None
        found = _candidates(learning, settings)                                                  # 6
        verdicts = _check_all(found, ports, published_view, tally, run_date)                     # 7
        passing, rejections = verdicts
        room = settings.max_publications - learning.published_on(run_date)                       # 8
        kept = passing[:max(room, 0)]
        for _ in passing[len(kept):]:
            tally.deferred += 1
            tally.reason("cap_deferred")
        if kept:
            baseline = _score(evaluate, published_view)                                          # 9
            if baseline is None:
                return defer("evaluator_unavailable")
        baseline_text = _fraction_text(baseline) if baseline is not None else ""
        learning.stage(claim, [_record(c) for c in kept], [_record(c, reason) for c, reason in rejections],
                       [_rejection_decision(c, reason, run_date, moment) for c, reason in rejections],
                       baseline_text)                                                            # 10
        tally.rejected += len(rejections)
        if not learning.staged_view(claim):
            return _complete(learning, claim, moment, tally, report, baseline_text or None, None)
    if not baseline_text:
        # staged rows without a persisted baseline: score the published view now (staged rows are not in it)
        score = _score(evaluate, published_view)
        if score is None:
            return defer("evaluator_unavailable")
        baseline_text = _fraction_text(score)
    baseline = Fraction(baseline_text)

    staged = learning.staged_view(claim)                                                         # 11
    after = _score(evaluate, {**published_view, **staged})
    if after is None:
        return defer("evaluator_unavailable")

    mine = {term: record for term, record in learning.live().items() if term in staged}          # 12
    publish = after >= baseline
    action = outbox.published if publish else outbox.rejected
    decisions = [action(record.model_copy(update={"reason": None if publish else "evaluation_regressed"}), moment)
                 for record in mine.values()]
    room = settings.max_publications - learning.published_on(run_date)
    settled, dropped = learning.settle(claim, publish, room, decisions)
    if publish:
        tally.published += settled
    else:
        tally.rejected += settled
        tally.reason("evaluation_regressed", settled)
    tally.deferred += dropped
    if dropped:
        tally.reason("cap_deferred", dropped)
    return _complete(learning, claim, moment, tally, report, baseline_text, _fraction_text(after))


def _complete(learning: LearningStore, claim: Claim, moment: datetime, tally: _Tally,
              report: Callable[..., NightReport], baseline: str | None, after: str | None) -> NightReport:
    """Flushes, writes and flushes the run summary, marks the run completed and releases the claim (step 13)."""
    audited_now = outbox.flush(learning)[0]
    result = report("completed", tally)
    learning.add_decision(claim, outbox.night_run(result, moment, baseline, after))
    audited_now += outbox.flush(learning)[0]
    result = result.model_copy(update={"audited": result.audited + audited_now})
    learning.finish(claim, "completed", result.model_dump_json(), moment)
    learning.release(claim)
    return result


def _candidates(learning: LearningStore, settings: DalilaLearningSettings) -> list[Candidate]:
    blocked = learning.blocked_terms()
    live = learning.live()

    def skip(term: str, concept: ConceptRef) -> bool:
        if term in blocked or term in live:
            return True
        earlier = learning.record_for(term, concept)
        return earlier is not None and earlier.status == "rejected"

    return candidates(learning.term_evidence(), settings, skip)


def _check_all(found: list[Candidate], ports: NightPorts, published_view: Mapping[str, ConceptRef], tally: _Tally,
               run_date: date) -> tuple[list[Candidate], list[tuple[Candidate, str]]]:
    if not found:
        return [], []
    try:
        labels: Mapping[ConceptRef, Collection[str]] | None = ports.labels()
    except Exception as e:
        logger.warning("night labels unavailable: error=%s", type(e).__name__)
        labels = None
    view = dict(published_view)
    passing: list[Candidate] = []
    rejections: list[tuple[Candidate, str]] = []
    for candidate in found:
        verdict = check(candidate, labels=labels, view=view, ports=ports)
        if verdict.status == PASS:
            passing.append(candidate)
            view[candidate.term] = candidate.concept
        elif verdict.status == REJECT:
            rejections.append((candidate, verdict.reason or "rejected"))
            tally.reason(verdict.reason or "rejected")
        else:
            tally.deferred += 1
            tally.reason(verdict.reason or "deferred")
    return passing, rejections


def _record(candidate: Candidate, reason: str | None = None) -> NewRecord:
    return NewRecord(term=candidate.term, concept=candidate.concept, conversations=candidate.conversations,
                     dates=candidate.dates, consistency=candidate.consistency, reason=reason)


__all__ = ["Candidate", "NightPorts", "Verdict", "candidates", "check", "probe", "run_night", "label_index"]
