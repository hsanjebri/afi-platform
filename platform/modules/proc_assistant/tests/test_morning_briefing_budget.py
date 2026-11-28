"""The morning briefing budget (#88): 900 characters, 15 characters per second, named items dropped from the tail."""
from datetime import date

from modules.proc_assistant import morning_briefing as mb
from modules.proc_assistant.tests.morning_helpers import alert, facts, lot, save


def many_alerts(k: int, pad: str = ""):
    return [alert(f"AO {10 + i}, lot 2{pad}", due=date(2026, 12, 2)) for i in range(k)]


def many_lots(k: int, pad: str = ""):
    return [lot(f"{20 + i}.2", f"AO {20 + i}, lot 2{pad}", 0.8, "80 % (simulé)") for i in range(k)]


def test_900_chars_not_truncated_60s():
    assert mb.MAX_CHARS == 900 and mb.CHARS_PER_SECOND == 15
    assert mb.estimated_seconds("x" * 900) == 60
    briefing = mb.compose_morning_briefing(facts())
    assert briefing.truncated is False and len(briefing.text) <= mb.MAX_CHARS


def test_901_chars_truncates():
    briefing = mb.compose_morning_briefing(facts(new_alerts=many_alerts(40, " " + "x" * 60),
                                                turned_critical=many_lots(40, " " + "x" * 60),
                                                critical_total=40))
    assert briefing.truncated is True and len(briefing.text) <= mb.MAX_CHARS


def test_est_seconds_ceil():
    assert mb.estimated_seconds("x" * 900) == 60
    assert mb.estimated_seconds("x" * 901) == 61
    assert mb.estimated_seconds("x" * 15) == 1
    assert mb.estimated_seconds("x" * 16) == 2


def test_truncation_keeps_counts_and_bf18():
    briefing = mb.compose_morning_briefing(facts(new_alerts=many_alerts(40, " " + "x" * 60),
                                                turned_critical=many_lots(40, " " + "x" * 60),
                                                critical_total=40))
    assert briefing.truncated is True
    assert "40 nouvelles alertes" in briefing.text
    assert "40 lots sont devenus critiques" in briefing.text
    assert briefing.text.endswith(mb.BF18)


def test_fourth_named_item_becomes_et_autres():
    alerts = mb.compose_morning_briefing(facts(new_alerts=many_alerts(4))).text
    assert "AO 12, lot 2" in alerts and "AO 13, lot 2" not in alerts and "et 1 autre" in alerts
    critical = mb.compose_morning_briefing(facts(turned_critical=many_lots(4), critical_total=4)).text
    assert "AO 22, lot 2" in critical and "AO 23, lot 2" not in critical and "et 1 autre" in critical
