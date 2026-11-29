"""Zone and lot facts come from `dalila_tools` sheets; every printed figure is a tool figure (#297)."""
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask


def test_lot_fact_prints_the_recorded_area_and_zone():
    reply, state = ask("parle-moi du lot 5002", state=STEPS["ranked"], language="fr")
    assert (reply.outcome, reply.route) == ("answered", "facts")
    assert "Lot 5002 (zone 5)" in reply.text and "5000 m²" in reply.text
    assert [(tag.kind, tag.ref) for tag in reply.tags if tag.kind == "LOT"] == [("LOT", 5002)]
    assert state.focus_lot_id == 5002 and reply.step == "ranked"


def test_a_distance_without_a_record_is_said_not_invented():
    reply, _ = ask("quelle est la distance au port du lot 5002 ?", state=STEPS["ranked"], language="fr")
    assert "non renseignée" in reply.text and "km" not in reply.text


def test_zone_fact_counts_the_lots_of_the_zone():
    reply, _ = ask("quelle est la superficie de Zone A", state=STEPS["governorate"], language="fr")
    assert "Zone 5 : 3 lot(s)" in reply.text


def test_unknown_lot_is_not_found_not_invented():
    reply, _ = ask("parle-moi du lot 99999", state=STEPS["ranked"], language="fr")
    assert reply.outcome == "no_source" and "99999" in reply.text


def test_a_lot_in_a_hidden_zone_is_not_disclosed():
    from modules.dalila_conversation.tests.conversation_helpers import FakeReads, lot, world, zone

    base = world()
    fake = FakeReads([*base.lots, lot(9001, 9, area=777)], [*base.zones, zone(9, 10, visible=False)])
    reply, _ = ask("parle-moi du lot 9001", state=STEPS["ranked"], language="fr", fake=fake)
    assert reply.outcome == "no_source" and "777" not in reply.text


def test_without_a_subject_the_lot_is_asked():
    reply, _ = ask("quelle est la superficie ?", state=STEPS["governorate"].model_copy(update={"zone_code": None}),
                   language="fr")
    assert reply.outcome in ("question", "restate")


def test_figures_are_in_the_visitors_language_script_rules():
    reply, _ = ask("القسط 5002", state=STEPS["ranked"], language="ar")
    assert "5002" in reply.text and "5000" in reply.text
