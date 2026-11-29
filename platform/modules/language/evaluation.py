"""Self-test of detection on labelled sentences: a check of the code path, never a product result.

An item is correct when the evaluation label of the detected language and script equals its label, or when
both are None. A confident error is a wrong answer that is not flagged low confidence.
"""
from kernel.data_levels import DATA_LEVELS, DataLevel
from modules.language.contract import (
    ADOPTION_POLICIES, AdoptionPolicy, Detection, DetectionReport, LabelledText, PolicyComparison, VarietyScore,
    variety_code)
from modules.language.detection import DEFAULT_POLICY, _analyse, _consult, _settle, detect


def _score(n: int, correct: int, confident_errors: int) -> VarietyScore:
    return VarietyScore(n=n, correct=correct, accuracy=(correct / n if n else 0.0), confident_errors=confident_errors)


def _check_level(level) -> None:
    if level is not None and level not in DATA_LEVELS:
        raise ValueError(f"unknown data level: {level!r}")


def _report(items: list[LabelledText], results: list[Detection], *, path: str, policy: AdoptionPolicy | None,
            counts: dict[str, int]) -> DetectionReport:
    groups: dict[str, dict[str, list[int]]] = {"per_variety": {}, "per_kind": {}}
    overall = [0, 0, 0]
    for item, result in zip(items, results):
        found = None if result.language is None else variety_code(result.language, result.script)
        ok = found == item.variety
        confident_error = (not ok) and not result.low_confidence
        for table, key in (("per_variety", item.variety or "none"), ("per_kind", item.kind)):
            cell = groups[table].setdefault(key, [0, 0, 0])
            cell[0] += 1
            cell[1] += ok
            cell[2] += confident_error
        overall[0] += 1
        overall[1] += ok
        overall[2] += confident_error
    return DetectionReport(
        path=path,
        per_variety={k: _score(*v) for k, v in sorted(groups["per_variety"].items())},
        per_kind={k: _score(*v) for k, v in sorted(groups["per_kind"].items())},
        overall=_score(*overall),
        policy=policy,
        model_status_counts=dict(sorted(counts.items())),
    )


def _count(results: list[Detection]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for result in results:
        counts[result.model_status] = counts.get(result.model_status, 0) + 1
    return counts


def evaluate_detection(items: list[LabelledText], *, use_model: bool = False,
                       level: DataLevel | None = None) -> DetectionReport:
    _check_level(level)
    results = [detect(item.text, level=level, use_model=use_model) for item in items]
    return _report(items, results, path="code_and_model" if use_model else "code",
                   policy=DEFAULT_POLICY if use_model else None, counts=_count(results))


def compare_adoption_policies(items: list[LabelledText], *, level: DataLevel | None = None) -> PolicyComparison:
    """Every adoption policy on the same model answers: one consult per item, one settlement per policy."""
    _check_level(level)
    prepared = []
    model_calls: dict[str, int] = {}
    for item in items:
        analysis = _analyse(item.text)
        if isinstance(analysis, Detection):
            prepared.append((analysis, None, None))
            continue
        decision, status = _consult(analysis, item.text, level, True)
        if status not in ("not_needed", "not_allowed"):
            model_calls[status] = model_calls.get(status, 0) + 1
        prepared.append((analysis, decision, status))

    def settle(policy: AdoptionPolicy, use_model: bool) -> list[Detection]:
        out = []
        for analysis, decision, status in prepared:
            if isinstance(analysis, Detection):
                out.append(analysis)
            else:
                out.append(_settle(analysis, decision, status if use_model else (
                    "not_needed" if status == "not_needed" else "not_allowed"), policy))
        return out

    code_results = settle(DEFAULT_POLICY, False)
    reports = {}
    for policy in ADOPTION_POLICIES:
        results = settle(policy, True)
        reports[policy] = _report(items, results, path="code_and_model", policy=policy, counts=_count(results))
    code_only = _report(items, code_results, path="code", policy=None, counts=_count(code_results))
    return PolicyComparison(level=level, model_calls=dict(sorted(model_calls.items())), code_only=code_only,
                            reports=reports)


def select_adoption_policy(comparison: PolicyComparison) -> AdoptionPolicy:
    """The policy with the most correct answers among those that add no confident error and lose no variety."""
    if not comparison.model_calls.get("used"):
        return "record_only"
    base = comparison.code_only
    best: AdoptionPolicy = "record_only"
    best_correct = None
    for policy in ADOPTION_POLICIES:  # tie-break order: the first policy with the top score wins
        report = comparison.reports.get(policy)
        if report is None:
            continue
        if report.overall.confident_errors > base.overall.confident_errors:
            continue
        if any(report.per_variety.get(v, VarietyScore(n=0, correct=0, accuracy=0.0, confident_errors=0)).correct
               < score.correct for v, score in base.per_variety.items()):
            continue
        if best_correct is None or report.overall.correct > best_correct:
            best, best_correct = policy, report.overall.correct
    return best


def target_status(report: DetectionReport, targets: dict[str, float], kind: str = "plain") -> dict[str, dict]:
    """Per variety: the proposed target, the measured accuracy, whether it is met. A self-test of the code path.

    `report` should come from items of one kind (plain by default); the figures are never a product result.
    """
    out: dict[str, dict] = {}
    for variety, target in sorted(targets.items()):
        measured = report.per_variety[variety].accuracy
        out[variety] = {"target": target, "measured": measured, "met": measured >= target,
                        "self_test": True, "kind": kind}
    return out
