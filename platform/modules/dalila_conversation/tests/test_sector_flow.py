"""The sector step: pure flow and buttons, the vocabulary being monkeypatched with invented slugs."""
import pytest
from pydantic import ValidationError

from modules.dalila_conversation import choices, contract, flow
from modules.dalila_conversation.choices import restart_choice
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_tools.contract import SectorOption


def _offer(monkeypatch, *slugs):
    options = tuple(SectorOption(slug=s, label_fr=f"Secteur {s}", label_ar=f"قطاع {s}") for s in slugs)
    monkeypatch.setattr(choices.tools, "incentive_sector_options", lambda: options)


def _governorate(value=10):
    return choices._option(f"governorate:{value}", fr="G", ar="غ", en="G", de="G", tr="G", value=value)


def test_governorate_goes_to_zone_when_no_sector_offered():
    after = flow.next_state(DialogueState(), choice=_governorate())
    assert (after.step, after.governorate_id, after.sector_code) == ("zone", 10, None)


def test_governorate_goes_to_sector_when_offered():
    after = flow.next_state(DialogueState(sector_code="sector_a"), choice=_governorate(), sectors_offered=True)
    assert (after.step, after.governorate_id, after.sector_code) == ("sector", 10, None)


def test_sector_choice_stores_code_and_goes_to_zone():
    state = DialogueState(step="sector", governorate_id=10)
    after = flow.next_state(state, choice=choices._named("sector:sector_a", "A", "أ", None), sectors_offered=True)
    assert (after.step, after.sector_code, after.governorate_id) == ("zone", "sector_a", 10)


def test_sector_step_refuses_a_zone_key():
    state = DialogueState(step="sector", governorate_id=10)
    with pytest.raises(flow.TransitionRefused):
        flow.next_state(state, choice=choices._named("zone:3", "Z", "ز", 3), sectors_offered=True)
    with pytest.raises(flow.TransitionRefused):
        flow.next_state(state, sectors_offered=True)


def test_settle_moves_a_stale_sector_state_to_zone():
    state = DialogueState(step="sector", governorate_id=10)
    assert flow.settle(state, sectors_offered=False).step == "zone"
    assert flow.settle(state, sectors_offered=True) is state


def test_settle_keeps_other_states():
    for step in ("governorate", "zone", "area", "ranked", "done"):
        state = DialogueState(step=step)
        assert flow.settle(state, sectors_offered=False) is state


def test_sector_buttons_in_catalogue_order_then_other_then_restart(monkeypatch):
    _offer(monkeypatch, "sector_b", "sector_a")
    options = choices.choices_for(DialogueState(step="sector", governorate_id=10))
    assert [o.key for o in options] == ["sector:sector_b", "sector:sector_a", "sector:other", contract.RESTART_KEY]
    assert all(o.value is None for o in options)


def test_no_sector_buttons_when_vocabulary_empty(monkeypatch):
    _offer(monkeypatch)
    assert choices.sector_choices() == []
    assert choices.choices_for(DialogueState(step="sector")) == []


def test_sector_labels_in_every_language(monkeypatch):
    _offer(monkeypatch, "sector_a")
    first, other, restart = choices.sector_choices()
    recorded_fr = "Secteur sector_a"          # recorded in French and Arabic only: Latin-script languages read the French
    assert first.labels == {"fr": recorded_fr, "ar": "قطاع sector_a", "en": recorded_fr, "de": recorded_fr,
                            "tr": recorded_fr}
    assert other.labels == {"fr": "Autre secteur", "ar": "قطاع آخر", "en": "Other sector",
                            "de": "Anderer Sektor", "tr": "Diğer sektör"}
    assert restart == restart_choice()


def test_old_state_without_sector_code_loads():
    state = DialogueState.model_validate_json('{"step": "zone", "governorate_id": 10}')
    assert state.sector_code is None


@pytest.mark.parametrize("bad", ["Sector_a", "sector a", "1abc", "", "a" * 33])
def test_state_rejects_sector_code_with_space_or_uppercase(bad):
    with pytest.raises(ValidationError):
        DialogueState(sector_code=bad)


def test_sector_step_active_follows_the_vocabulary(monkeypatch):
    _offer(monkeypatch)
    assert contract.sector_step_active() is False
    _offer(monkeypatch, "sector_a")
    assert contract.sector_step_active() is True
