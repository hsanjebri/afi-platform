"""Language view: released fr/ar cells per day; held cells are absent, never 0."""
from modules.insights import contract as insights
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, DAY_FROM, DAY_TO, TURN, row, use_summary


def language(monkeypatch, rows):
    use_summary(monkeypatch, rows)
    return insights.dalila_phase_two(DAY_FROM, DAY_TO).language


def lang(day, value, events=10, sessions=5):
    return row(day, TURN, "language", value, events=events, sessions=sessions)


def test_five_released_four_withheld(monkeypatch):
    assert language(monkeypatch, [lang(D1, "fr", sessions=5), lang(D1, "ar", sessions=4)]) == []
    cells = language(monkeypatch, [lang(D1, "fr", sessions=5), lang(D1, "ar", sessions=5)])
    assert [(c.language, c.n_sessions) for c in cells] == [("ar", 5), ("fr", 5)]


def test_no_cross_day_sum(monkeypatch):
    assert language(monkeypatch, [lang(D1, "fr", sessions=3), lang(D2, "fr", sessions=3)]) == []


def test_n_sessions_kept_per_day_not_added(monkeypatch):
    cells = language(monkeypatch, [lang(D1, "fr", sessions=6), lang(D2, "fr", sessions=7)])
    assert [(c.day, c.n_sessions) for c in cells] == [(D1, 6), (D2, 7)]


def test_missing_language_is_absent_not_zero(monkeypatch):
    cells = language(monkeypatch, [lang(D1, "ar", sessions=9)])
    assert [c.language for c in cells] == ["ar"]


def test_unknown_language_dropped(monkeypatch):
    assert language(monkeypatch, [lang(D1, "en"), lang(D1, "")]) == []


def test_conversation_languages_outside_the_view_are_dropped_not_failed(monkeypatch):
    rows = [lang(D1, "fr")] + [lang(D1, code) for code in ("en", "de", "tr")]
    assert [c.language for c in language(monkeypatch, rows)] == ["fr"]


def test_other_dimensions_do_not_leak_in(monkeypatch):
    assert language(monkeypatch, [row(D1, TURN, "outcome", "fr", sessions=9)]) == []


def test_empty_range(monkeypatch):
    assert language(monkeypatch, []) == []
