"""The policy comparison (one consult per item) and the written selection rule, on hand-built and fake data."""
import pytest

from modules.inference import contract as inference
from modules.language.contract import (
    ADOPTION_POLICIES, DetectionReport, LabelledText, PolicyComparison, VarietyScore, compare_adoption_policies,
    select_adoption_policy)

LOW = "mkdj qsdf wxcv rtyu"  # no evidence: the code is not confident, so the model is consulted
CONFIDENT = "bonjour merci beaucoup pour votre aide avec le dossier"


def _score(n, correct, confident_errors=0):
    return VarietyScore(n=n, correct=correct, accuracy=(correct / n if n else 0.0), confident_errors=confident_errors)


def _report(varieties, confident_errors=0, path="code_and_model", policy=None):
    """varieties: name -> (n, correct)"""
    n = sum(v[0] for v in varieties.values())
    correct = sum(v[1] for v in varieties.values())
    return DetectionReport(path=path, policy=policy, per_variety={k: _score(*v) for k, v in varieties.items()},
                           per_kind={}, overall=_score(n, correct, confident_errors))


BASE = {"fr": (10, 8), "arq": (10, 5)}


def _comparison(overrides=None, used=5):
    """overrides: policy -> (varieties, confident_errors); other policies equal the code-only report."""
    overrides = overrides or {}
    code = _report(BASE, 2, path="code")
    reports = {p: _report(*(overrides.get(p, (BASE, 2))), policy=p) for p in ADOPTION_POLICIES}
    return PolicyComparison(level="public", model_calls={"used": used} if used else {"timeout": 3},
                            code_only=code, reports=reports)


def test_confident_errors_equal_to_code_only_qualify_and_one_more_is_excluded():
    better = {"fr": (10, 9), "arq": (10, 5)}
    assert select_adoption_policy(_comparison({"unguarded": (better, 2)})) == "unguarded"
    assert select_adoption_policy(_comparison({"unguarded": (better, 3)})) == "record_only"


def test_variety_correct_equal_to_code_only_qualifies_and_one_less_is_excluded():
    assert select_adoption_policy(_comparison({"keep_low": ({"fr": (10, 9), "arq": (10, 5)}, 2)})) == "keep_low"
    assert select_adoption_policy(_comparison({"keep_low": ({"fr": (10, 10), "arq": (10, 4)}, 2)})) == "record_only"


def test_ties_go_by_the_listed_order():
    better = {"fr": (10, 9), "arq": (10, 5)}
    every = {p: (better, 2) for p in ADOPTION_POLICIES if p != "record_only"}
    assert select_adoption_policy(_comparison(every)) == "guarded"
    del every["guarded"]
    assert select_adoption_policy(_comparison(every)) == "top_two"
    del every["top_two"]
    assert select_adoption_policy(_comparison(every)) == "no_arq_ayl"
    del every["no_arq_ayl"]
    assert select_adoption_policy(_comparison(every)) == "keep_low"
    del every["keep_low"]
    assert select_adoption_policy(_comparison(every)) == "unguarded"


def test_no_used_consult_returns_record_only():
    better = {"fr": (10, 10), "arq": (10, 5)}
    assert select_adoption_policy(_comparison({"unguarded": (better, 0)}, used=0)) == "record_only"


def test_record_only_is_returned_when_nothing_else_qualifies():
    worse = {"fr": (10, 10), "arq": (10, 4)}
    every = {p: (worse, 2) for p in ADOPTION_POLICIES if p != "record_only"}
    assert select_adoption_policy(_comparison(every)) == "record_only"


def test_policy_better_overall_but_losing_one_item_in_a_variety_is_not_chosen():
    greedy = {"fr": (10, 10), "arq": (10, 4)}  # +2 overall, but one arq item lost
    modest = {"fr": (10, 9), "arq": (10, 5)}  # +1 overall
    assert select_adoption_policy(_comparison({"unguarded": (greedy, 2), "guarded": (modest, 2)})) == "guarded"


def _fake(monkeypatch, calls=None):
    def decide(request):
        if calls is not None:
            calls.append(request.messages[1].content)
        probabilities = {o: (0.99 if o == request.options[0] else 0.01 / max(1, len(request.options) - 1))
                         for o in request.options}
        return inference.Decision(task="language.detect", choice=request.options[0], probabilities=probabilities,
                                  usage=inference.CallUsage(provider="fake", model="fake-1", latency_ms=1,
                                                            trace_id="t"))

    monkeypatch.setattr(inference, "decide", decide)


ITEMS = [LabelledText(text=LOW, variety="fr", kind="plain"),
         LabelledText(text="mkdj qsdf wxcv", variety="fr", kind="plain"),
         LabelledText(text=CONFIDENT, variety="fr", kind="plain")]


def test_each_item_consults_the_model_once(monkeypatch):
    calls = []
    _fake(monkeypatch, calls)
    comparison = compare_adoption_policies(ITEMS, level="public")
    assert len(calls) == 2  # the two low-confidence items, once each, not once per policy
    assert comparison.model_calls == {"used": 2}


def test_comparison_reports_every_policy_and_code_only(monkeypatch):
    _fake(monkeypatch)
    comparison = compare_adoption_policies(ITEMS, level="public")
    assert comparison.kind == "self_test" and comparison.level == "public"
    assert set(comparison.reports) == set(ADOPTION_POLICIES)
    assert comparison.code_only.path == "code" and comparison.code_only.policy is None
    for policy, report in comparison.reports.items():
        assert report.policy == policy and report.overall.n == len(ITEMS)
    assert comparison.reports["record_only"].overall == comparison.code_only.overall
    assert comparison.code_only.model_status_counts == {"not_allowed": 2, "not_needed": 1}


def test_empty_item_list():
    comparison = compare_adoption_policies([])
    assert comparison.model_calls == {}
    assert comparison.code_only.overall.n == 0
    assert all(r.overall.n == 0 for r in comparison.reports.values())
    assert select_adoption_policy(comparison) == "record_only"
