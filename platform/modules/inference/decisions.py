"""Decision maths: a distribution over the allowed options, computed by code.

Pure functions, no I/O. Options are labelled A to Z. Two paths give a distribution: token
log-probabilities (`from_logprobs`) or a verbalised answer (`from_verbalized`). The choice is
the arg max computed by `choose`, earliest option on a tie.

The probabilities describe a model's choice among the options. They are model output, never a
computed business fact: not a deadline, a penalty, an amount, a threshold or a risk score.
Errors never quote the model's output or the options.
"""
import json
import math
import string
from typing import Literal

MAX_OPTIONS = 26
SUM_TOLERANCE = 1e-9


class InvalidDecision(ValueError):
    """The model's answer is not a valid distribution over the options. Carries no output text."""


def labels(n: int) -> list[str]:
    """The labels `A`.. for `n` options, 2 to 26."""
    if not 2 <= n <= MAX_OPTIONS:
        raise InvalidDecision("the number of options must be between 2 and 26")
    return list(string.ascii_uppercase[:n])


def instruction(options: list[str], mode: Literal["logprobs", "verbalized"]) -> str:
    """Code-owned English instruction listing the options under their labels."""
    lbls = labels(len(options))
    lines = ["Choose exactly one of the following options.", "Options:"]
    lines += [f"[{label}] {option}" for label, option in zip(lbls, options)]
    if mode == "logprobs":
        lines.append("Answer with the single letter of the chosen option and nothing else.")
    else:
        lines.append(
            "Answer with a JSON object that maps each letter to your probability for that option, "
            'for example {"A": 0.7, "B": 0.3}. Answer with JSON only.'
        )
    return "\n".join(lines)


def _normalise(scores: list[float]) -> list[float]:
    """Scale finite non-negative scores to sum to one (max-scaled so nothing overflows)."""
    peak = max(scores)
    if not peak > 0.0:
        raise InvalidDecision("the scores sum to zero")
    scaled = [s / peak for s in scores]
    total = math.fsum(scaled)
    return [s / total for s in scaled]


def from_logprobs(top: dict[str, float], labels: list[str]) -> list[float]:
    """Distribution over `labels` from one token position's token -> log-probability map.

    Tokens are stripped and upper-cased, so " a" counts for "A"; tokens that normalise to the
    same label are combined by log-sum-exp. Tokens that are not a label are ignored, labels that
    never appear get 0, non-finite values are ignored. With no usable label the answer is invalid.
    """
    wanted = set(labels)
    found: dict[str, list[float]] = {}
    for token, value in top.items():
        label = token.strip().upper()
        if label in wanted and isinstance(value, (int, float)) and math.isfinite(value):
            found.setdefault(label, []).append(float(value))
    if not found:
        raise InvalidDecision("no option label among the token probabilities")
    combined = {}
    for label, values in found.items():
        peak = max(values)
        combined[label] = peak + math.log(math.fsum(math.exp(v - peak) for v in values))
    top_value = max(combined.values())
    weights = [math.exp(combined[label] - top_value) if label in combined else 0.0 for label in labels]
    return _normalise(weights)


def _strip_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```") and len(stripped) >= 6:
        inner = stripped[3:-3]
        first, sep, rest = inner.partition("\n")
        if sep and first.strip().isalnum():  # a language tag such as "json"
            inner = rest
        return inner.strip()
    return stripped


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise InvalidDecision("duplicate keys")
    return dict(pairs)


def _parse_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidDecision("a probability is not a number")
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise InvalidDecision("a probability is not finite and non-negative")
    return number


def from_verbalized(text: str, labels: list[str], options: list[str]) -> list[float]:
    """Distribution over `labels` from a verbalised answer.

    Accepted: a JSON object (one code fence allowed) whose keys are labels and whose values are
    finite numbers >= 0 with a positive sum (missing labels are 0, the values are renormalised);
    else a bare label, a bare bracketed label such as `[A]`, or the exact option text, which gives a
    one-hot distribution. Anything else
    is invalid: the answer is never guessed.
    """
    if len(labels) != len(options):
        raise InvalidDecision("labels and options differ in length")
    text = text.rpartition("</think>")[2]  # some gateways emit the end of an empty reasoning block first
    body = _strip_fence(text)
    try:
        parsed = json.loads(body, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
    except InvalidDecision:
        raise
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        if not parsed or any(key not in labels for key in parsed):
            raise InvalidDecision("the answer has a key that is not an option label")
        scores = [_parse_number(parsed[label]) if label in parsed else 0.0 for label in labels]
        return _normalise(scores)
    bare = text.strip()
    if len(bare) == 3 and bare[0] == "[" and bare[2] == "]" and bare[1] in labels:
        bare = bare[1]
    if bare in labels:
        return [1.0 if label == bare else 0.0 for label in labels]
    matches = [i for i, option in enumerate(options) if option == bare]
    if len(matches) == 1:
        return [1.0 if i == matches[0] else 0.0 for i in range(len(options))]
    raise InvalidDecision("the answer is not a distribution, a label or an option")


def _reject_constant(_name: str) -> float:
    raise InvalidDecision("NaN and infinity are not allowed")


def choose(dist: list[float], labels: list[str], options: list[str]) -> tuple[str, dict[str, float]]:
    """The arg max option (earliest on a tie) and the distribution keyed by option text."""
    if not (len(dist) == len(labels) == len(options)):
        raise InvalidDecision("distribution, labels and options differ in length")
    if len(set(options)) != len(options):
        raise InvalidDecision("duplicate options")
    if any(not (isinstance(p, (int, float)) and math.isfinite(p) and 0.0 <= p <= 1.0) for p in dist):
        raise InvalidDecision("a probability is outside [0, 1]")
    if abs(math.fsum(dist) - 1.0) > SUM_TOLERANCE:
        raise InvalidDecision("the probabilities do not sum to one")
    best = 0
    for i, p in enumerate(dist):
        if p > dist[best]:
            best = i
    return options[best], {option: float(p) for option, p in zip(options, dist)}
