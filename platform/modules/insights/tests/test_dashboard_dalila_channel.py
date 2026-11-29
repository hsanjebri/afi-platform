"""Channel view: released cells per day; a held channel is absent, never 0; unknown values never get in."""
from modules.insights import contract as insights
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, DAY_FROM, DAY_TO, TURN, row, use_summary


def channel(monkeypatch, rows):
    use_summary(monkeypatch, rows)
    return insights.dalila_phase_two(DAY_FROM, DAY_TO).channel


def chan(day, value, events=10, sessions=5):
    return row(day, TURN, "channel", value, events=events, sessions=sessions)


def test_five_sessions_released_four_withholds_the_whole_day(monkeypatch):
    view = channel(monkeypatch, [chan(D1, "web", sessions=5), chan(D1, "widget", sessions=4)])
    assert view.cells == []                      # one cell of 4 withholds the whole breakdown of the day
    released = channel(monkeypatch, [chan(D1, "web", sessions=5), chan(D1, "widget", sessions=5)])
    assert released.status == "ok"
    assert [(c.channel, c.n_sessions) for c in released.cells] == [("web", 5), ("widget", 5)]


def test_no_cross_day_sum(monkeypatch):
    assert channel(monkeypatch, [chan(D1, "web", sessions=3), chan(D2, "web", sessions=3)]).cells == []


def test_absent_channel_is_none_not_zero(monkeypatch):
    view = channel(monkeypatch, [chan(D1, "mobile", sessions=7)])
    assert {c.channel for c in view.cells} == {"mobile"}      # web and widget have no cell, not a zero cell


def test_unlisted_value_never_reaches_the_view(monkeypatch):
    assert channel(monkeypatch, [chan(D1, "https://x.test", sessions=9)]).cells == []


def test_empty_range(monkeypatch):
    view = channel(monkeypatch, [])
    assert view.status == "ok" and view.cells == []
