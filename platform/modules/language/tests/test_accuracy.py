"""Self-test of the detection code path on the labelled sentences: a check of the code, never a product result.

Every threshold below is proposed and to_confirm.
"""

import json
from pathlib import Path

import pytest

from modules.inference import contract as inference
from modules.language.contract import LabelledText
from modules.language.detection import DEFAULT_POLICY
from modules.language.evaluation import evaluate_detection, target_status

DATA = Path(__file__).parent / "data" / "labelled_sentences.jsonl"

# The plan's proposed targets for the accuracy of the CODE path on plain items (to_confirm). Not all are met today.
TARGETS = {  # to_confirm
    "fr": 0.90, "en": 0.90, "de": 0.90, "tr": 0.90, "ar": 0.85,
    "aeb": 0.80, "aeb-Latn": 0.80, "arq": 0.60, "ayl": 0.60,
}
# What the code path measured today for a variety whose target is not met: a floor that must not regress.
# It is explicitly NOT a target.
REGRESSION_FLOORS = {"aeb": 0.45, "ayl": 0.10}
# Targets recorded as not met by the code path: variety -> (target, measured as correct/n, measured accuracy).
# The test below fails when one becomes met (remove the entry) or when any other target stops being met.
TARGETS_NOT_MET = {"aeb": (0.80, "7/14", 7 / 14), "ayl": (0.60, "2/14", 2 / 14)}
GROUP_ACCURACY_MIN = 0.70  # to_confirm
MIXED_AEB_MATRIX_MEASURED = (6, 9)  # correct, n: target NOT MET
MIXED_AEB_MATRIX_FLOOR = 0.60
OVERALL_CONFIDENT_ERROR_MAX = 0.05  # to_confirm
NO_CONFIDENT_ERROR_KINDS = ("short", "empty", "emoji", "url")


@pytest.fixture(scope="module")
def items() -> list[LabelledText]:
    rows = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [LabelledText(text=r["text"], variety=r["variety"], kind=r["kind"]) for r in rows]


@pytest.fixture(scope="module")
def report(items):
    return evaluate_detection(items, use_model=False)


def _plain(items, variety):
    plain = [i for i in items if i.kind == "plain" and i.variety == variety]
    assert plain
    return evaluate_detection(plain, use_model=False).per_variety[variety]


@pytest.mark.parametrize("variety", sorted(set(TARGETS) - set(TARGETS_NOT_MET)))
def test_plain_accuracy_meets_target(items, variety):
    score = _plain(items, variety)
    assert score.accuracy >= TARGETS[variety], (variety, score)


@pytest.mark.parametrize("variety", sorted(REGRESSION_FLOORS))
def test_code_path_floor_where_target_not_met(items, variety):
    # Tunisian in Arabic script measures 7/14 = 0.50 and Libyan 2/14 = 0.14 by code alone, against the proposed
    # targets of 0.80 and 0.60: NOT MET. The misses are low-confidence answers, where the design hands over to
    # the decision model. This asserts only the regression floor, never the target.
    score = _plain(items, variety)
    assert score.accuracy >= REGRESSION_FLOORS[variety], score


def test_targets_not_met_are_declared(items):
    report = evaluate_detection([i for i in items if i.kind == "plain"], use_model=False)
    status = target_status(report, TARGETS)
    assert all(v["self_test"] for v in status.values())
    unmet = {k for k, v in status.items() if not v["met"]}
    assert unmet == set(TARGETS_NOT_MET), (unmet, status)  # a newly met target must be removed from the declaration
    for variety, (target, _label, measured) in TARGETS_NOT_MET.items():
        assert status[variety]["target"] == target
        assert status[variety]["measured"] == pytest.approx(measured)


def test_no_confident_error_on_plain_dialect_items(items):
    for variety in ("ar", "aeb", "aeb-Latn", "arq", "ayl"):
        assert _plain(items, variety).confident_errors == 0, variety


def test_mixed_fr_matrix_group(report):
    group = report.per_kind["mixed_fr_matrix"]
    assert group.accuracy >= GROUP_ACCURACY_MIN, group
    assert group.confident_errors == 0, group  # no confident Tunisian on a French sentence


def test_mixed_aeb_matrix_group_floor_target_not_met(report):
    # The proposed group target (GROUP_ACCURACY_MIN = 0.70) is NOT MET since weak evidence no longer switches the
    # standard language off: 6/9 = 0.667 measured. Only the regression floor is asserted, never the target.
    group = report.per_kind["mixed_aeb_matrix"]
    assert group.n == 9 and group.correct == MIXED_AEB_MATRIX_MEASURED[0]
    assert group.accuracy >= MIXED_AEB_MATRIX_FLOOR, group
    assert group.accuracy < GROUP_ACCURACY_MIN  # remove this declaration when the target becomes met


def test_no_confident_error_on_short_empty_emoji_url(report):
    for kind in NO_CONFIDENT_ERROR_KINDS:
        assert report.per_kind[kind].confident_errors == 0, (kind, report.per_kind[kind])


def test_confident_error_rate_overall(report):
    assert report.overall.confident_errors / report.overall.n <= OVERALL_CONFIDENT_ERROR_MAX, report.overall


def test_report_groups_by_kind_and_is_self_test(items, report):
    assert report.kind == "self_test" and report.path == "code"
    kinds = {i.kind for i in items}
    assert set(report.per_kind) == kinds
    for kind in kinds:
        assert report.per_kind[kind].n == sum(1 for i in items if i.kind == kind)
    assert set(report.per_variety) == {i.variety or "none" for i in items}
    assert report.overall.n == len(items) == sum(s.n for s in report.per_variety.values())
    assert report.overall.correct == sum(s.correct for s in report.per_kind.values())
    assert report.overall.confident_errors == sum(s.confident_errors for s in report.per_kind.values())
    assert evaluate_detection(items, use_model=False) == report  # deterministic


def test_reverse_cases_with_wrong_model(items, monkeypatch):
    reverse = [i for i in items if i.kind in ("mixed_fr_matrix", "mixed_aeb_matrix")]
    wrong = {i.text[:500]: ("aeb" if i.kind == "mixed_fr_matrix" else "fr") for i in reverse}

    def decide(request):
        choice = wrong[request.messages[1].content]
        if choice not in request.options:  # the stand-in can only answer with an offered code
            choice = request.options[0]
        rest = 0.01 / max(1, len(request.options) - 1)
        probabilities = {o: (0.99 if o == choice else rest) for o in request.options}
        usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
        return inference.Decision(task="language.detect", choice=choice, probabilities=probabilities, usage=usage)

    monkeypatch.setattr(inference, "decide", decide)
    result = evaluate_detection(reverse, use_model=True)
    assert result.path == "code_and_model" and result.kind == "self_test"
    assert result.model_status_counts and "blocked" not in result.model_status_counts
    for kind in ("mixed_fr_matrix", "mixed_aeb_matrix"):
        assert result.per_kind[kind].confident_errors == 0, (kind, result.per_kind[kind])


def test_evaluate_detection_forwards_level(items, monkeypatch):
    seen = []

    def decide(request):
        seen.append(request.messages[1].level)
        usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
        probabilities = {o: 1 / len(request.options) for o in request.options}
        return inference.Decision(task="language.detect", choice=request.options[0],
                                  probabilities=probabilities, usage=usage)

    monkeypatch.setattr(inference, "decide", decide)
    evaluate_detection(items, use_model=True, level="public")
    assert seen and set(seen) == {"public"}
    seen.clear()
    evaluate_detection(items, use_model=True)
    assert seen and set(seen) == {None}


def test_evaluate_detection_rejects_unknown_level(items):
    with pytest.raises(ValueError):
        evaluate_detection(items[:3], use_model=True, level="secret")


def test_report_policy_is_the_default_only_when_the_model_is_used(items, monkeypatch):
    def decide(request):
        probabilities = {o: (0.99 if o == request.options[0] else 0.01) for o in request.options}
        usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
        return inference.Decision(task="language.detect", choice=request.options[0], probabilities=probabilities,
                                  usage=usage)

    monkeypatch.setattr(inference, "decide", decide)
    sample = items[:5]
    assert evaluate_detection(sample, use_model=True, level="public").policy == DEFAULT_POLICY
    assert evaluate_detection(sample, use_model=False).policy is None
