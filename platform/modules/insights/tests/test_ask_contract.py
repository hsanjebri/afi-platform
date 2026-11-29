from datetime import date
from typing import get_args

import pytest
from pydantic import ValidationError

from modules.insights.contract import ASK_MAX, AskAnswer, AskFilters, AskRequest, MetricId


def test_ask_request_bounds():
    with pytest.raises(ValidationError):
        AskRequest(question="")
    with pytest.raises(ValidationError):
        AskRequest(question="x" * (ASK_MAX + 1))
    assert AskRequest(question="x" * ASK_MAX).question == "x" * 500
    assert ASK_MAX == 500


def test_answer_defaults_carry_no_number():
    answer = AskAnswer(status="not_understood", as_of=date(2026, 1, 1), available_metrics=[])
    assert answer.value is None
    assert answer.lots is None
    assert answer.forecast is None
    assert answer.label is None
    assert answer.metric is None
    assert answer.unknown_terms == [] and answer.candidates == [] and answer.governorates == []
    assert answer.filters == AskFilters()
    assert answer.filters.zone is None and answer.filters.governorate is None


def test_metric_ids_closed():
    assert set(get_args(MetricId)) == {"late_tenders", "open_tenders", "near_j120_lots",
                                       "avg_evaluation_days", "completion_forecast"}
    assert len(get_args(MetricId)) == 5
