"""Voice at the sector step: the generic label matcher picks a sector button, in French and in Arabic."""
from modules.dalila_conversation import choices, spoken
from modules.dalila_conversation.contract import DialogueState
from modules.dalila_tools.contract import SectorOption


def _buttons(monkeypatch):
    options = (SectorOption(slug="sector_a", label_fr="Agroalimentaire", label_ar="الصناعات الغذائية"),
               SectorOption(slug="sector_b", label_fr="Textile", label_ar="النسيج"))
    monkeypatch.setattr(choices.tools, "incentive_sector_options", lambda: options)
    return choices.choices_for(DialogueState(step="sector", governorate_id=10))


def test_french_utterance_picks_the_sector(monkeypatch):
    assert spoken.match_choice("agroalimentaire", _buttons(monkeypatch)) == "sector:sector_a"


def test_arabic_utterance_picks_the_sector(monkeypatch):
    assert spoken.match_choice("النسيج", _buttons(monkeypatch)) == "sector:sector_b"


def test_autre_secteur_picks_other(monkeypatch):
    assert spoken.match_choice("autre secteur", _buttons(monkeypatch)) == "sector:other"


def test_arabic_other_picks_other(monkeypatch):
    assert spoken.match_choice("قطاع آخر", _buttons(monkeypatch)) == "sector:other"


def test_unrelated_utterance_matches_nothing(monkeypatch):
    assert spoken.match_choice("bonjour tout le monde", _buttons(monkeypatch)) is None
