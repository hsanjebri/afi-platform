"""Spoken dates, day counts and plural agreement of the morning briefing (#88)."""
from datetime import date

import pytest

from modules.proc_assistant import morning_briefing as mb


@pytest.mark.parametrize("value, text", [
    (date(2026, 12, 1), "1er décembre 2026"),
    (date(2026, 12, 2), "2 décembre 2026"),
    (date(2026, 12, 31), "31 décembre 2026"),
])
def test_spoken_date(value, text):
    assert mb.spoken_date(value) == text


@pytest.mark.parametrize("days_left, text", [
    (-2, "dépassée depuis 2 jours"),
    (-1, "dépassée depuis 1 jour"),
    (0, "aujourd'hui"),
    (1, "demain"),
    (2, "dans 2 jours"),
])
def test_spoken_due(days_left, text):
    assert mb.spoken_due(days_left) == text


@pytest.mark.parametrize("n, text", [(0, "0 alerte"), (1, "1 alerte"), (2, "2 alertes")])
def test_plural(n, text):
    assert mb.plural(n, "alerte") == text
