"""Tools in English: every output function on the synthetic data set, no French fragment, the same digits as the
French output, and the recommendations of a save proposal in each language."""
import re
from collections import Counter

import pytest

from modules.proc_assistant import labels, tools
from modules.proc_assistant.tools import BriefingOutput
from modules.proc_or import contract as or_contract
from modules.proc_or.contract import ORSettings, SaveResult

# every French inline fragment of tools.py (words of the sentences, not of the label tables)
FRENCH_TOOL_FRAGMENTS = (
    "risque", "étape bloquante", "signature projetée", "non calculable", "données manquantes", "Non listé",
    "marché introuvable", "lot suivi", "lots suivis", "à risque", "ouverts", "examiné", "sauvé",
    "Propositions simulées", "Direction", "Calendrier", "séance", "solveur", "à placer", "expirée", "Plafond",
    "jours", " jour", "Expirations", "zone de risque", "alerte", "échéance", "niveau", "dépassée", "restant",
    "autre AO", "autres AO", "surveillance", "statut", "commission le", "conseil le", "Recommandation",
    "à confirmer", "actuel", "AO ", "lot ouvert", "attendues", "contre", "sortent", "sort de",
)

CALLS = {
    "lots_at_risk": lambda lang: tools.lots_at_risk(language=lang),
    "tender_status": lambda lang: tools.tender_status(tender=111, language=lang),
    "save_tender_options": lambda lang: tools.save_tender_options(tender=111, language=lang),
    "save_all_options": lambda lang: tools.save_all_options(language=lang),
    "commission_schedule": lambda lang: tools.commission_schedule(language=lang),
    "what_if_evaluation": lambda lang: tools.what_if_evaluation(evaluation_max_days=10, language=lang),
    "current_alerts": lambda lang: tools.current_alerts(language=lang),
    "open_portfolio": lambda lang: tools.open_portfolio(language=lang),
}


@pytest.fixture(autouse=True)
def small_runs(monkeypatch):
    monkeypatch.setattr(tools, "OR_SETTINGS", ORSettings(n_runs=200, solver_time_limit_s=2))


def texts_of(out: BriefingOutput) -> list[str]:
    return [out.summary, *(i.line for i in out.items)]


def digits_of(out: BriefingOutput) -> Counter:
    return Counter(re.findall(r"\d+", " ".join(texts_of(out))))


@pytest.mark.parametrize("name", CALLS)
def test_english_output_has_no_french_fragment(name):
    out = CALLS[name]("en")
    assert isinstance(out, BriefingOutput) and out.summary
    for text in texts_of(out):
        for fragment in FRENCH_TOOL_FRAGMENTS:
            assert fragment not in text, (name, fragment, text)


@pytest.mark.parametrize("name", CALLS)
def test_english_digits_equal_french_digits(name):
    assert digits_of(CALLS[name]("en")) == digits_of(CALLS[name]("fr"))


def test_synthetic_data_exercises_the_line_paths():
    assert tools.lots_at_risk(language="en").items or tools.current_alerts(language="en").items
    assert tools.commission_schedule(language="en").items


def test_english_labels_appear_in_english_lines():
    out = tools.current_alerts(language="en")
    assert out.items
    alert_lines = [i.line for i in out.items if not i.line.startswith("Not listed")]
    assert all(line.startswith("tender ") and " : " in line for line in alert_lines)
    assert any("due on" in line and "overdue by" in line for line in alert_lines)


def test_real_expired_lots_carry_english_recommendations():
    lines = [i.line for i in tools.save_tender_options(tender=111, language="en").items]
    recommendations = [x for x in lines if x.startswith("Recommendation (to be confirmed): ")]
    assert recommendations
    for text in recommendations:
        assert any(labels.ALTERNATIVE[k]["en"] in text for k in labels.ALTERNATIVE)
    french = tools.save_tender_options(tender=111, language="fr")
    assert any(i.line.startswith("Recommandation (à confirmer) : ") for i in french.items)


# ---- hand-built results -----------------------------------------------------------------------------------------
FR_EXTEND = labels.ALTERNATIVE["extend_offer_validity"]["fr"]
FR_RELAUNCH = labels.ALTERNATIVE["relaunch_consultation"]["fr"]


def save_result(n=1, status="cannot_save", alternatives=(), keys=()):
    return SaveResult(lot_id=str(n), n=n, status=status, threshold=0.5, current_risk=0.8, current_simulated=True,
                      alternatives=list(alternatives), alternative_keys=list(keys))


def keyed():
    return save_result(alternatives=[FR_EXTEND, FR_RELAUNCH], keys=["extend_offer_validity", "relaunch_consultation"])


def run_save(monkeypatch, result, language):
    monkeypatch.setattr(or_contract, "save_all", lambda threshold=0.5, settings=None, as_of=None: [result])
    return [i.line for i in tools.save_all_options(language=language).items]


def test_keyed_cannot_save_in_english(monkeypatch):
    lines = run_save(monkeypatch, keyed(), "en")
    assert lines[1:] == [
        "Recommendation (to be confirmed): " + labels.ALTERNATIVE["extend_offer_validity"]["en"] + " (tender 1)",
        "Recommendation (to be confirmed): " + labels.ALTERNATIVE["relaunch_consultation"]["en"] + " (tender 1)"]
    assert lines[0] == "tender 1 : cannot be saved with these levers, current risk 80 % (simulated)"
    assert not any(f in " ".join(lines) for f in ("Vérifier", "Préparer", "juriste"))


def test_keyed_cannot_save_in_arabic_is_arabic(monkeypatch):
    for language in ("ar", "aeb"):
        lines = run_save(monkeypatch, keyed(), language)
        assert lines[1:] == [
            "توصية للتأكيد : " + labels.ALTERNATIVE["extend_offer_validity"]["ar"] + " (طلب العروض 1)",
            "توصية للتأكيد : " + labels.ALTERNATIVE["relaunch_consultation"]["ar"] + " (طلب العروض 1)"]
        assert "(النص بالفرنسية)" not in " ".join(lines)
        assert not re.search(r"[A-Za-zé]{4,}", " ".join(lines[1:]))


def test_keyed_cannot_save_in_french_is_proc_or_wording(monkeypatch):
    lines = run_save(monkeypatch, keyed(), "fr")
    assert lines[1:] == [f"Recommandation (à confirmer) : {FR_EXTEND} (AO 1)",
                         f"Recommandation (à confirmer) : {FR_RELAUNCH} (AO 1)"]
    assert FR_EXTEND == ("Vérifier avec le juriste la possibilité de demander aux soumissionnaires la prolongation "
                         "de la validité de leurs offres (à confirmer).")


def test_expired_keyed_result_renders_alternatives_too(monkeypatch):
    result = save_result(status="expired", alternatives=[FR_EXTEND, FR_RELAUNCH],
                         keys=["extend_offer_validity", "relaunch_consultation"])
    lines = run_save(monkeypatch, result, "en")
    assert lines[0].startswith("tender 1 : offers expired") and len(lines) == 3


def test_keyless_alternative_keeps_french_and_arabic_and_gets_a_fixed_sentence_in_english(monkeypatch):
    text = "Texte libre sans clé (à confirmer)."
    result = save_result(alternatives=[text])
    assert run_save(monkeypatch, result, "fr")[1] == f"Recommandation (à confirmer) : {text} (AO 1)"
    for language in ("ar", "aeb"):
        assert run_save(monkeypatch, result, language)[1] == f"توصية للتأكيد (النص بالفرنسية) : {text} (طلب العروض 1)"
    english = run_save(monkeypatch, result, "en")[1]
    assert english == f"Recommendation (to be confirmed): {labels.ALTERNATIVE_UNKEYED['en']} (tender 1)"
    assert text not in english


def test_misaligned_keys_count_as_keyless(monkeypatch):
    result = save_result(alternatives=[FR_EXTEND, FR_RELAUNCH], keys=["extend_offer_validity"])
    lines = run_save(monkeypatch, result, "en")
    assert lines[1:] == [f"Recommendation (to be confirmed): {labels.ALTERNATIVE_UNKEYED['en']} (tender 1)"] * 2


def test_english_recommendation_marker_and_old_arabic_marker():
    assert tools.RECOMMENDATION["en"] == "Recommendation (to be confirmed): "
    assert tools.RECOMMENDATION["ar"] == "توصية للتأكيد : "
    assert tools.RECOMMENDATION_UNKEYED_AR == "توصية للتأكيد (النص بالفرنسية) : "


@pytest.mark.parametrize("k,expected", [(0, "0 lots"), (1, "1 lot"), (2, "2 lots")])
def test_plural_en_boundaries(k, expected):
    assert tools._plural_en(k, "lot", "lots") == expected


def test_unknown_tender_in_english(monkeypatch):
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [])
    assert tools.save_tender_options(tender=999, language="en").summary == "tender 999 : tender not found"
