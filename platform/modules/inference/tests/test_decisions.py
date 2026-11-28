import math
import random

import pytest

from modules.inference.decisions import (
    InvalidDecision, choose, from_logprobs, from_verbalized, instruction, labels,
)


def test_logprobs_two_labels_known_values():
    dist = from_logprobs({"A": math.log(0.75), "B": math.log(0.25)}, ["A", "B"])
    assert dist == pytest.approx([0.75, 0.25])


def test_logprobs_all_equal_scores_are_uniform():
    assert from_logprobs({"A": -1.0, "B": -1.0, "C": -1.0}, labels(3)) == pytest.approx([1 / 3] * 3)


def test_logprobs_combines_space_prefixed_tokens():
    top = {"A": math.log(0.2), " a": math.log(0.2), "B": math.log(0.6), "the": -0.1}
    assert from_logprobs(top, ["A", "B"]) == pytest.approx([0.4, 0.6])


def test_logprobs_missing_label_is_zero_and_prefix_tokens_are_not_labels():
    dist = from_logprobs({"A": -0.5, "AB": -0.1, "B": -2.0}, ["A", "B", "C"])
    assert dist[2] == 0.0
    assert dist == pytest.approx([math.exp(-0.5) / (math.exp(-0.5) + math.exp(-2.0)),
                                  math.exp(-2.0) / (math.exp(-0.5) + math.exp(-2.0)), 0.0])


def test_logprobs_without_any_label_is_invalid():
    for top in ({}, {"yes": -0.1}, {"A": float("nan")}, {"A": float("inf")}):
        with pytest.raises(InvalidDecision):
            from_logprobs(top, ["A", "B"])


def test_logprobs_extreme_values_do_not_underflow():
    dist = from_logprobs({"A": -1e5, "B": -1e5 - 1.0}, ["A", "B"])
    assert dist == pytest.approx([1 / (1 + math.exp(-1)), math.exp(-1) / (1 + math.exp(-1))])
    dominant = from_logprobs({"A": 0.0, "B": -1e9, "C": float("-inf")}, labels(3))
    assert dominant == [1.0, 0.0, 0.0]


def test_verbalized_json_is_renormalised():
    assert from_verbalized('{"A": 2, "B": 6}', ["A", "B", "C"], ["x", "y", "z"]) == pytest.approx([0.25, 0.75, 0.0])


def test_verbalized_code_fence_is_stripped():
    assert from_verbalized('```json\n{"A": 1, "B": 1}\n```', ["A", "B"], ["x", "y"]) == pytest.approx([0.5, 0.5])


def test_verbalized_bare_label_and_exact_option_are_one_hot():
    opts = ["alpha", "beta"]
    assert from_verbalized(" B \n", ["A", "B"], opts) == [0.0, 1.0]
    assert from_verbalized("alpha", ["A", "B"], opts) == [1.0, 0.0]


@pytest.mark.parametrize("text", [
    '{"C": 1, "A": 1}', '{"A": -1, "B": 2}', '{"A": NaN, "B": 1}', '{"A": Infinity}', '{"A": 0, "B": 0}',
    '{}', '{"A": 1, "A": 2}', '{"A": true}', '{"A": "0.5"}', "I think the answer is A", "Alpha", "a",
    "", "[1, 2]", '{"A": 1e999}',
])
def test_verbalized_rejects_unknown_key_negative_nan_zero_sum_and_prose(text):
    with pytest.raises(InvalidDecision):
        from_verbalized(text, ["A", "B"], ["alpha", "beta"])


def test_invalid_decision_never_quotes_the_output():
    secret = "SECRET-REPLY-TEXT"
    with pytest.raises(InvalidDecision) as info:
        from_verbalized(secret, ["A", "B"], ["x", "y"])
    assert secret not in str(info.value)


def test_tie_goes_to_the_earliest_option():
    choice, dist = choose([0.0, 0.5, 0.5, 0.0], labels(4), ["w", "x", "y", "z"])
    assert choice == "x"
    assert dist == {"w": 0.0, "x": 0.5, "y": 0.5, "z": 0.0}
    assert choose([0.5, 0.5], labels(2), ["p", "q"])[0] == "p"


def test_choose_rejects_invalid_distributions():
    bad = [[0.5, 0.4], [1.2, -0.2], [float("nan"), 1.0], [0.5], [0.5, 0.5, 0.0]]
    for dist in bad:
        with pytest.raises(InvalidDecision):
            choose(dist, ["A", "B"], ["x", "y"])
    with pytest.raises(InvalidDecision):
        choose([0.5, 0.5], ["A", "B"], ["x", "x"])


def test_labels_boundary_26_and_27():
    assert labels(2) == ["A", "B"]
    assert labels(26)[-1] == "Z" and len(labels(26)) == 26
    for n in (27, 1, 0, -1):
        with pytest.raises(InvalidDecision):
            labels(n)


def test_instruction_renders_bracketed_labels():
    text = instruction(["oui", "non"], "logprobs")
    assert "[A] oui" in text and "[B] non" in text
    assert not any(line.startswith(("A. ", "B. ")) for line in text.split("\n"))
    assert "JSON" in instruction(["oui", "non"], "verbalized")


def test_verbalized_accepts_a_bracketed_label():
    assert from_verbalized("[A]", ["A", "B"], ["oui", "non"]) == [1.0, 0.0]
    assert from_verbalized("  [B]\n", ["A", "B"], ["oui", "non"]) == [0.0, 1.0]
    for bad in ("[a]", "[AA]", "[ A ]", "[C]", "[A", "A]"):
        with pytest.raises(InvalidDecision):
            from_verbalized(bad, ["A", "B"], ["oui", "non"])


def test_distribution_invariants_hold_for_random_inputs():
    rng = random.Random(20261127)
    for _ in range(2000):
        n = rng.randint(2, 26)
        lbls = labels(n)
        options = [f"option-{i}" for i in range(n)]
        if rng.random() < 0.5:
            top = {label: rng.uniform(-50, 0) for label in lbls if rng.random() < 0.8}
            top.update({f" {k.lower()}": rng.uniform(-50, 0) for k in list(top) if rng.random() < 0.2})
            top["filler"] = rng.uniform(-5, 0)
            top[lbls[0]] = rng.uniform(-50, 0)
            dist = from_logprobs(top, lbls)
        else:
            body = ", ".join(f'"{label}": {rng.choice([0, rng.random(), rng.random() * 1e6])}'
                             for label in lbls if rng.random() < 0.8)
            body = body or f'"{lbls[0]}": 1'
            if '": 0' in body and all(part.strip().endswith(": 0") for part in body.split(",")):
                body = f'"{lbls[0]}": 1'
            dist = from_verbalized("{" + body + "}", lbls, options)
        choice, by_option = choose(dist, lbls, options)
        assert list(by_option) == options
        assert all(0.0 <= p <= 1.0 for p in by_option.values())
        assert abs(sum(by_option.values()) - 1.0) <= 1e-9
        assert choice in options
        assert by_option[choice] == max(by_option.values())
        assert choice == options[dist.index(max(dist))]


def test_verbalized_answer_after_an_empty_think_close():
    assert from_verbalized('</think>{"A": 1, "B": 3}', ["A", "B"], ["x", "y"]) == [0.25, 0.75]
    assert from_verbalized("</think>\nB", ["A", "B"], ["x", "y"]) == [0.0, 1.0]
