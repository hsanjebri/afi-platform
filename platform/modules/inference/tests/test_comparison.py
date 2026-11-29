"""The comparison is computed by code and asserted numerically."""
from datetime import UTC, datetime

import pytest

from modules.inference.comparison import (
    compare,
    count_spend_unknown,
    normalize_words,
    numeric_tokens,
    word_similarity,
)
from modules.inference.contract import CallUsage, Recording, ReplayOutcome
from modules.inference.meter import MeterRow


def usage(cost=0.5, inp=10, out=5, ms=40) -> CallUsage:
    return CallUsage(provider="fake", model="fake.b", input_tokens=inp, output_tokens=out, cost_usd=cost,
                     latency_ms=ms, trace_id="t" * 32)


def original(reply="the delay is 120 days", operation="generate") -> Recording:
    return Recording(id=1, seq=1, recorded_at=datetime(2026, 11, 29, tzinfo=UTC), trace_id="t" * 32,
                     task="proc.gen", operation=operation, level="internal", model="fake.a",
                     request=[{"role": "user", "content": "q", "level": "internal"}], reply=reply, usage=usage())


def outcome(reply="the delay is 120 days", chosen=None, u=None, error=None) -> ReplayOutcome:
    return ReplayOutcome(recording_id=1, chosen=chosen, reply=reply, usage=u if u is not None else usage(),
                         error_kind=error)


def test_identical_reply_similarity_is_one():
    assert compare(original(), outcome()).similarity == 1.0


def test_disjoint_reply_similarity_is_zero():
    assert word_similarity("alpha beta", "gamma delta") == 0.0


def test_empty_reply_boundaries():
    assert word_similarity("", "") == 1.0 and word_similarity("   ...", "") == 1.0
    assert word_similarity("a", "") == 0.0 and word_similarity("", "a") == 0.0


def test_partial_similarity_is_the_sequence_ratio():
    assert word_similarity("a b c d", "a b c x") == pytest.approx(0.75)


def test_decision_agreement_same_choice_and_different_choice():
    rec = original("option-a", "decide")
    assert compare(rec, outcome("", chosen="option-a")).agreement == 1.0
    assert compare(rec, outcome("", chosen="option-b")).agreement == 0.0
    assert compare(rec, outcome("", chosen=None)).agreement == 0.0


def test_generate_agreement_ignores_case_and_punctuation():
    assert compare(original("Hello, World!"), outcome("hello world")).agreement == 1.0
    assert compare(original("Hello, World!"), outcome("hello there")).agreement == 0.0
    assert normalize_words("A-b_c") == ["a", "b", "c"]


def test_numbers_preserved_counts_distinct_tokens():
    result = compare(original("120 days then 120 then 5,5 and 7"), outcome("7 and 120 only"))
    assert (result.numbers_expected, result.numbers_preserved) == (3, 2)
    assert numeric_tokens("1.5 and 2") == {"1.5", "2"}


def test_numbers_boundary_120_is_not_121():
    result = compare(original("120 days"), outcome("121 days"))
    assert (result.numbers_expected, result.numbers_preserved) == (1, 0)
    assert compare(original("no digits"), outcome("none")).numbers_expected == 0


def test_cost_tokens_latency_come_from_usage():
    result = compare(original(), outcome(u=usage(cost=0.25, inp=7, out=3, ms=99)))
    assert (result.cost_usd, result.tokens, result.latency_ms) == (0.25, 10, 99)
    assert result.cost_known is True


def test_zero_price_marks_cost_unknown():
    result = compare(original(), outcome(u=usage(cost=0.0)))
    assert result.cost_usd == 0.0 and result.cost_known is False


def test_blocked_outcome_is_a_row_without_text():
    result = compare(original(), ReplayOutcome(recording_id=1, error_kind="PolicyBlocked"), failed_rows=0)
    assert result.error_kind == "PolicyBlocked" and result.agreement == 0.0 and result.tokens == 0
    assert result.numbers_expected == 1 and result.cost_known is False


def row(error_kind, outcome_="failed") -> MeterRow:
    return MeterRow(trace_id="t" * 32, task="proc.gen", operation="generate", priority="live",
                    data_level="internal", outcome=outcome_, error_kind=error_kind)


def test_failed_timeout_counts_as_spend_unknown_and_not_configured_does_not():
    assert count_spend_unknown([row("timeout")]) == 1
    for code in ("not_configured", "guard_unavailable", "guard_refused", "guard_skipped", "scan_refused"):
        assert count_spend_unknown([row(code)]) == 0, code
    assert count_spend_unknown([row("timeout"), row("timeout", "ok"), row("server_error")]) == 2
    assert compare(original(), outcome(), failed_rows=2).spend_unknown == 2
