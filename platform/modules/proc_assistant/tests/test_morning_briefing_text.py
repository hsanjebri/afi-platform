"""The morning briefing text (#88): a code template over fixed facts, grounded and always ending with BF18."""
import pytest

from modules.grounding.contract import grounding_problems
from modules.proc_assistant import morning_briefing as mb
from modules.proc_assistant.tests.morning_helpers import FULL_TEXT, alert, facts, lot, save


def compose(**over):
    return mb.compose_morning_briefing(facts(**over))


def test_fixed_facts_give_exact_text():
    assert compose().text == FULL_TEXT


def test_text_is_grounded():
    briefing = compose()
    assert grounding_problems(briefing.text, briefing.grounding_facts) == []


def test_every_alert_and_lot_display_is_in_text():
    briefing = compose()
    assert "1 nouvelle alerte" in briefing.text
    assert "1 lot" in briefing.text
    assert "80 % (simulé)" in briefing.text and "90 % (simulé)" in briefing.text
    assert "1er décembre 2026" in briefing.text and "2 décembre 2026" in briefing.text
    assert "8 décembre 2026" in briefing.text


def test_zero_alerts_sentence():
    assert mb.NO_ALERTS in compose(new_alerts=[]).text


def test_one_alert_singular():
    assert "1 nouvelle alerte" in compose().text


def test_two_alerts_plural():
    text = compose(new_alerts=[alert(), alert("AO 13")]).text
    assert "2 nouvelles alertes" in text


def test_no_critical_lot_has_no_worst_sentence():
    briefing = compose(turned_critical=[], critical_total=0, worst=None, worst_save=None)
    assert "Le lot le plus exposé" not in briefing.text
    assert mb.NO_TURNED in briefing.text


def test_no_save_result_sentence():
    briefing = compose(worst=lot(), worst_save=None)
    assert "Pour le sauver" not in briefing.text


@pytest.mark.parametrize("status, sentence", [
    ("saved", "Pour le sauver, recommandation simulée"),
    ("cannot_save", "Les leviers du modèle ne le sauvent pas"),
    ("expired", "Les offres de ce lot sont expirées"),
    ("missing_dates", "Les dates de ce lot manquent"),
    ("already_safe", "Ce lot est déjà sous le seuil"),
    ("not_open", "Ce lot n'est pas ouvert"),
])
def test_each_save_status_sentence(status, sentence):
    actions = ["Demander la prolongation de la validité des offres"] if status == "cannot_save" else []
    assert sentence in compose(worst_save=save(status, actions)).text


def test_simule_label_on_every_risk_and_recommendation():
    briefing = compose()
    assert briefing.facts.worst.risk_display.endswith("(simulé)")
    assert briefing.facts.turned_critical[0].risk_display.endswith("(simulé)")
    assert briefing.facts.worst_save.label == "simulé" and briefing.facts.label == "simulé"


def test_bf18_sentence_always_last():
    for briefing in (compose(), compose(new_alerts=[], turned_critical=[], critical_total=0, worst=None,
                                       worst_save=None)):
        assert briefing.text.endswith(mb.BF18)


def test_risks_unavailable_says_so_without_figures():
    text = compose(turned_critical=[], critical_total=0, worst=None, worst_save=None, risks_available=False).text
    assert mb.RISKS_UNAVAILABLE in text
    assert "risque" not in text.replace("Risques", "")
    assert "Le lot le plus exposé" not in text
