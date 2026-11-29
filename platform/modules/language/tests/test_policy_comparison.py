"""The whole labelled set under every adoption policy, with an oracle and a liar standing in for the model.

No model and no network: `inference.decide` is replaced by a stand-in that answers per item, by looking the item up
from the text it was sent. The tables below are a regression record measured once on these stand-ins, never a
product result.
"""
import json
import threading
from pathlib import Path

import pytest

from modules.inference import contract as inference
from modules.language import inference_port
from modules.language.contract import (
    ADOPTION_POLICIES, LabelledText, compare_adoption_policies, detect, select_adoption_policy, variety_code)

DATA = Path(__file__).parent / "data" / "labelled_sentences.jsonl"
TEXT_CHARS = 500  # what the module sends to the model of each text
LONG_BUDGET_S = 100.0  # the stand-ins answer at once; a slow machine must never turn an answer into a timeout

# Per fake: policy -> {variety: (correct, confident_errors)} for aeb, arq, ayl and "overall". Measured once.
_CODE = {"aeb": (11, 0), "arq": (14, 0), "ayl": (2, 0), "overall": (152, 0)}
PINNED = {
    "oracle": {
        "code_only": _CODE,
        "record_only": _CODE,
        "guarded": {"aeb": (20, 0), "arq": (14, 0), "ayl": (2, 0), "overall": (163, 0)},
        "top_two": {"aeb": (20, 0), "arq": (15, 0), "ayl": (14, 0), "overall": (176, 0)},
        "no_arq_ayl": {"aeb": (20, 0), "arq": (14, 0), "ayl": (2, 0), "overall": (163, 0)},
        "keep_low": {"aeb": (21, 0), "arq": (16, 0), "ayl": (16, 0), "overall": (180, 0)},
        "unguarded": {"aeb": (21, 0), "arq": (16, 0), "ayl": (16, 0), "overall": (180, 0)},
    },
    "liar": {
        "code_only": _CODE,
        "record_only": _CODE,
        "guarded": {"aeb": (10, 0), "arq": (14, 0), "ayl": (2, 0), "overall": (141, 0)},
        "top_two": {"aeb": (10, 9), "arq": (13, 1), "ayl": (2, 11), "overall": (140, 28)},
        "no_arq_ayl": {"aeb": (1, 9), "arq": (14, 1), "ayl": (2, 11), "overall": (114, 28)},
        "keep_low": {"aeb": (1, 0), "arq": (5, 0), "ayl": (0, 0), "overall": (103, 0)},
        "unguarded": {"aeb": (1, 9), "arq": (5, 1), "ayl": (0, 11), "overall": (103, 28)},
    },
}
PINNED_SELECTION = {"oracle": "keep_low", "liar": "record_only"}


def _language(variety):
    return None if variety is None else ("aeb" if variety == "aeb-Latn" else variety)


@pytest.fixture(scope="module")
def items() -> list[LabelledText]:
    rows = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [LabelledText(text=r["text"], variety=r["variety"], kind=r["kind"]) for r in rows]


def _usage():
    return inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")


def _stand_in(items, kind):
    by_text = {i.text[:TEXT_CHARS]: i for i in items}
    code_only = {i.text[:TEXT_CHARS]: detect(i.text, use_model=False) for i in items}

    def pick(item, options):
        truth = _language(item.variety)
        if kind == "oracle":
            return truth if truth in options else options[0]
        code = code_only[item.text[:TEXT_CHARS]]
        code_found = None if code.language is None else variety_code(code.language, code.script)
        if code_found != item.variety and code.language in options:
            return code.language  # agrees with the code's wrong answer: the path that made confident errors
        return next((o for o in options if o != truth), options[0])

    def decide(request):
        item = by_text[request.messages[1].content]
        choice = pick(item, request.options)
        rest = 0.01 / max(1, len(request.options) - 1)
        probabilities = {o: (0.99 if o == choice else rest) for o in request.options}
        return inference.Decision(task="language.detect", choice=choice, probabilities=probabilities,
                                  usage=_usage())

    return decide


def _comparison(items, kind):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(inference, "decide", _stand_in(items, kind))
        mp.setattr(inference_port, "DETECT_BUDGET_S", LONG_BUDGET_S)
        return compare_adoption_policies(items, level="public")


@pytest.fixture(scope="module")
def oracle(items):
    return _comparison(items, "oracle")


@pytest.fixture(scope="module")
def liar(items):
    return _comparison(items, "liar")


def test_the_fakes_were_really_consulted(oracle, liar):
    for comparison in (oracle, liar):
        assert comparison.level == "public"
        assert comparison.model_calls.get("used", 0) > 0
        assert set(comparison.model_calls) <= {"used"}  # nothing blocked, timed out or unavailable
        assert comparison.code_only.path == "code"
        assert set(comparison.reports) == set(ADOPTION_POLICIES)


def test_liar_model_adds_no_confident_error_under_guarded(liar):
    base = liar.code_only.overall.confident_errors
    for policy in ("guarded", "keep_low"):
        assert liar.reports[policy].overall.confident_errors <= base, policy


def test_liar_model_shows_confident_errors_under_unguarded(liar):
    # the measurement can see the failure, so the test above cannot pass vacuously
    assert liar.reports["unguarded"].overall.confident_errors > liar.code_only.overall.confident_errors
    assert liar.reports["unguarded"].overall.confident_errors > 0


def test_liar_model_cannot_change_arq_or_ayl_correct_counts(liar):
    for policy in ("guarded", "no_arq_ayl"):
        for variety in ("arq", "ayl"):
            assert (liar.reports[policy].per_variety[variety].correct
                    == liar.code_only.per_variety[variety].correct), (policy, variety)


def test_liar_model_leaves_arq_and_ayl_scores_unchanged_under_guarded(liar):
    for variety in ("arq", "ayl"):
        assert liar.reports["guarded"].per_variety[variety] == liar.code_only.per_variety[variety], variety


def test_liar_model_adds_confident_errors_under_no_arq_ayl(liar):
    def errors(report):
        return sum(report.per_variety[v].confident_errors for v in ("arq", "ayl"))

    assert errors(liar.reports["no_arq_ayl"]) > errors(liar.code_only)  # why guarded needs keep_low


def test_oracle_guarded_not_below_code_only(oracle):
    assert oracle.reports["guarded"].overall.correct >= oracle.code_only.overall.correct


def _qualifies(comparison, policy):
    report, base = comparison.reports[policy], comparison.code_only
    if report.overall.confident_errors > base.overall.confident_errors:
        return False
    return all(report.per_variety[v].correct >= s.correct for v, s in base.per_variety.items())


@pytest.mark.parametrize("fake", ["oracle", "liar"])
def test_selection_is_consistent_with_the_rule(fake, oracle, liar):
    comparison = {"oracle": oracle, "liar": liar}[fake]
    selected = select_adoption_policy(comparison)
    assert _qualifies(comparison, selected)
    best = comparison.reports[selected].overall.correct
    for policy in ADOPTION_POLICIES:
        if not _qualifies(comparison, policy):
            continue
        correct = comparison.reports[policy].overall.correct
        assert correct <= best, policy
        if correct == best:  # tied with the selection: it must come no earlier in the tie-break order
            assert ADOPTION_POLICIES.index(policy) >= ADOPTION_POLICIES.index(selected), policy


def test_oracle_selection_is_not_record_only(oracle):
    assert select_adoption_policy(oracle) != "record_only"


def test_liar_selection_is_not_unguarded(liar):
    assert select_adoption_policy(liar) != "unguarded"


def _table(comparison):
    out = {}
    for policy, report in comparison.reports.items():
        row = {v: (s.correct, s.confident_errors) for v, s in report.per_variety.items()
               if v in ("aeb", "arq", "ayl")}
        row["overall"] = (report.overall.correct, report.overall.confident_errors)
        out[policy] = row
    code = comparison.code_only
    out["code_only"] = {**{v: (code.per_variety[v].correct, code.per_variety[v].confident_errors)
                           for v in ("aeb", "arq", "ayl")},
                        "overall": (code.overall.correct, code.overall.confident_errors)}
    return out


def test_pinned_tables(oracle, liar):
    assert _table(oracle) == PINNED["oracle"]
    assert _table(liar) == PINNED["liar"]
    assert select_adoption_policy(oracle) == PINNED_SELECTION["oracle"]
    assert select_adoption_policy(liar) == PINNED_SELECTION["liar"]


def _same_scores(report, code_only):
    return (report.overall, report.per_variety, report.per_kind) == (
        code_only.overall, code_only.per_variety, code_only.per_kind)


def test_personal_level_blocks_every_consult(items, monkeypatch):
    # The real gate refuses personal data for every clearance (covered in the inference module); here the stand-in
    # refuses the way the gate does, and records whether anything beyond the refusal was reached.
    seen = []

    def decide(request):
        seen.append(request.messages[1].level)
        raise inference.PolicyBlocked("language.detect", request.messages[1].level, "internal")

    monkeypatch.setattr(inference, "decide", decide)
    comparison = compare_adoption_policies(items, level="personal")
    assert comparison.level == "personal"
    assert seen and set(seen) == {"personal"}
    assert set(comparison.model_calls) == {"blocked"} and comparison.model_calls["blocked"] == len(seen)
    for policy in ADOPTION_POLICIES:
        assert _same_scores(comparison.reports[policy], comparison.code_only), policy
    assert select_adoption_policy(comparison) == "record_only"


def test_all_timeouts_select_record_only(monkeypatch):
    # every consult outlives a tiny budget; the stand-in waits on an event that is released afterwards, bounded
    release = threading.Event()
    calls = []

    def decide(request):
        calls.append(request)
        release.wait(timeout=30)
        raise RuntimeError("released")

    monkeypatch.setattr(inference, "decide", decide)
    monkeypatch.setattr(inference_port, "DETECT_BUDGET_S", 0.05)
    two = [LabelledText(text="mkdj qsdf wxcv rtyu", variety="fr"),
           LabelledText(text="wxcv rtyu mkdj qsdf", variety="fr")]  # fewer than the pool's slots: none is "busy"
    try:
        comparison = compare_adoption_policies(two, level="public")
    finally:
        release.set()
    assert calls
    assert comparison.model_calls == {"timeout": 2}
    assert "used" not in comparison.model_calls
    for policy in ADOPTION_POLICIES:
        assert _same_scores(comparison.reports[policy], comparison.code_only), policy
    assert select_adoption_policy(comparison) == "record_only"
