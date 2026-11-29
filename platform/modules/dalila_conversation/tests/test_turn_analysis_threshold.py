"""A choice is kept at probability 0.5 or above, otherwise it is stored as `unknown`; the probability is injected."""
import pytest

from modules.dalila_conversation import analysis_options, contract, turn_analysis
from modules.dalila_conversation.tests.analysis_helpers import ALL_TASKS, FakeDecide


@pytest.fixture
def use(monkeypatch):
    def install(fake: FakeDecide) -> FakeDecide:
        monkeypatch.setattr(turn_analysis.inference, "decide", fake)
        return fake
    return install


def test_proba_049_unknown_050_kept(use):
    use(FakeDecide(0.49))
    below = contract.analyse_turn("je cherche un lot")
    use(FakeDecide(0.50))
    at = contract.analyse_turn("je cherche un lot")
    assert (below.profile, below.intent, below.stage, below.sentiment) == ("unknown",) * 4
    assert (at.profile, at.intent, at.stage, at.sentiment) == ("individual", "browse_lots", "discovering", "positive")


def test_threshold_is_the_code_constant():
    assert contract.MIN_CONFIDENCE == 0.5
    assert turn_analysis.confidence_threshold() == 0.5


def test_each_dimension_is_judged_on_its_own(use):
    probabilities = dict(zip(ALL_TASKS, [0.49, 0.5, 0.9, 0.1]))
    use(FakeDecide(probabilities))
    result = contract.analyse_turn("je cherche un lot")
    assert (result.profile, result.intent, result.stage, result.sentiment) == (
        "unknown", "browse_lots", "discovering", "unknown")


def test_one_call_per_dimension_with_code_written_options(use):
    fake = use(FakeDecide(0.9))
    contract.analyse_turn("je cherche un lot")
    assert fake.tasks == ALL_TASKS
    for request, dimension in zip(fake.requests, analysis_options.DIMENSIONS):
        assert request.options == analysis_options.options_for(dimension)
        assert request.options_level == "public"        # never None, which would mean confidential


def test_options_cover_every_code_but_unknown():
    for dimension in analysis_options.DIMENSIONS:
        codes = analysis_options.CODES[dimension]
        assert set(analysis_options.OPTIONS[dimension]) == set(codes) - {"unknown"}
        assert "unknown" in codes
        lines = analysis_options.options_for(dimension)
        assert len(set(lines)) == len(lines) and 2 <= len(lines) <= 26


def test_a_line_off_the_list_is_unknown(use, monkeypatch):
    def off_list(request):
        from modules.dalila_conversation.tests.analysis_helpers import USAGE
        from modules.inference.contract import Decision
        return Decision(task=request.task, choice="hors liste", probabilities={"hors liste": 1.0}, usage=USAGE)
    monkeypatch.setattr(turn_analysis.inference, "decide", off_list)
    result = contract.analyse_turn("je cherche un lot")
    assert result.profile == result.intent == result.stage == result.sentiment == "unknown"
