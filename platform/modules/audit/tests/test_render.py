from datetime import datetime, timedelta, timezone

import pytest

from modules.audit.contract import AuditEvent, Calculation, SourceRef, Validation, render_line

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
BAD = ["\n", "\r", "\t", "\u0085", " ", " "]


def _event(**kw):
    base = dict(at=NOW, actor="u1", actor_kind="user", module="m", action="proc_or.schedule_proposed",
                target="tender:12", dedupe_key="k1")
    base.update(kw)
    return AuditEvent(**base)


def _full(decision="confirmed"):
    return _event(
        sources=[SourceRef(kind="article", ref="art. 5", version="2014"),
                 SourceRef(kind="document", ref="d1")],
        calculation=Calculation(name="penalty", version="1.0"),
        validation=Validation(by="dg", at=NOW + timedelta(hours=1), decision=decision),
    )


def test_golden_french():
    assert render_line(_full()) == (
        "2026-01-01 12:00 UTC · user:u1 · proc_or.schedule_proposed · tender:12 · "
        "sources : article art. 5 (2014), document d1 · calcul : penalty 1.0 · "
        "validé par dg le 2026-01-01 13:00 UTC")


def test_golden_arabic():
    assert render_line(_full(), "ar") == (
        "2026-01-01 12:00 UTC · user:u1 · proc_or.schedule_proposed · tender:12 · "
        "المصادر : article art. 5 (2014), document d1 · الحساب : penalty 1.0 · "
        "صادق عليه dg في 2026-01-01 13:00 UTC")


def test_no_source_calculation_validation():
    assert render_line(_event()) == (
        "2026-01-01 12:00 UTC · user:u1 · proc_or.schedule_proposed · tender:12 · "
        "sources : aucune · calcul : aucun · sans validation humaine")
    assert render_line(_event(), "ar") == (
        "2026-01-01 12:00 UTC · user:u1 · proc_or.schedule_proposed · tender:12 · "
        "المصادر : لا شيء · الحساب : لا يوجد · دون مصادقة بشرية")


def test_rejected_validation():
    assert render_line(_full("rejected")).endswith("refusé par dg le 2026-01-01 13:00 UTC")
    assert render_line(_full("rejected"), "ar").endswith("رفضه dg في 2026-01-01 13:00 UTC")


def test_offset_input_is_rendered_in_utc():
    tz = timezone(timedelta(hours=1))
    event = _event(at=datetime(2026, 1, 1, 13, 30, tzinfo=tz),
                   validation=Validation(by="dg", at=datetime(2026, 1, 1, 0, 30, tzinfo=tz),
                                         decision="confirmed"))
    line = render_line(event)
    assert line.startswith("2026-01-01 12:30 UTC · ")
    assert line.endswith("le 2025-12-31 23:30 UTC")


@pytest.mark.parametrize("lang", ["fr", "ar"])
def test_line_is_single_line_whatever_the_fields_hold(lang):
    junk = "".join(f"a{c}" for c in BAD) + "".join(BAD) + "z"
    event = _event(
        actor=junk, target=junk,
        sources=[SourceRef(kind="article", ref=junk, version=junk)],
        calculation=Calculation(name=junk, version=junk),
        validation=Validation(by=junk, at=NOW, decision="confirmed"),
    )
    line = render_line(event, lang)
    for c in BAD:
        assert c not in line
    assert "  " not in line
    assert "a a a a a a z" in line  # control characters became spaces, runs collapsed
