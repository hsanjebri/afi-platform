"""Self-test of detection on labelled sentences: a check of the code path, never a product result.

An item is correct when the evaluation label of the detected language and script equals its label, or when
both are None. A confident error is a wrong answer that is not flagged low confidence.
"""
from modules.language.contract import DetectionReport, LabelledText, VarietyScore, variety_code
from modules.language.detection import detect


def _score(n: int, correct: int, confident_errors: int) -> VarietyScore:
    return VarietyScore(n=n, correct=correct, accuracy=(correct / n if n else 0.0), confident_errors=confident_errors)


def evaluate_detection(items: list[LabelledText], *, use_model: bool = False) -> DetectionReport:
    groups: dict[str, dict[str, list[int]]] = {"per_variety": {}, "per_kind": {}}
    overall = [0, 0, 0]
    for item in items:
        result = detect(item.text, use_model=use_model)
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
        path="code_and_model" if use_model else "code",
        per_variety={k: _score(*v) for k, v in sorted(groups["per_variety"].items())},
        per_kind={k: _score(*v) for k, v in sorted(groups["per_kind"].items())},
        overall=_score(*overall),
    )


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
