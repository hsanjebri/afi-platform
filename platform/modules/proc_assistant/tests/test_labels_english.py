"""Labels in English: every table has a non-empty `en` for every key, `lang_of` maps the languages, the risk
label and the lot label are localised."""
from typing import get_args

import pytest

from kernel.results import OBSERVED, SIMULATED
from modules.proc_assistant import labels
from modules.proc_or.contract import AlternativeKey

TABLES = {name: getattr(labels, name) for name in (
    "STATUS", "STEP", "MILESTONE", "ALERT_LEVEL", "RULE_KIND", "SAVE_STATUS", "LEVER", "LEVER_NAME", "SOLVER_STATUS",
    "ALTERNATIVE")}
FLAT = {name: getattr(labels, name) for name in (
    "STEP_UNDETERMINED", "TO_CONFIRM", "SIMULATED_NOTE", "SIMULATED_WORD", "DATE_UNSPECIFIED", "DRAFT_LABEL")}


@pytest.mark.parametrize("name", TABLES)
def test_every_keyed_table_has_english_for_every_key(name):
    table = TABLES[name]
    assert table
    for key, entry in table.items():
        assert set(entry) >= {"fr", "ar", "en"}, (name, key)
        assert all(entry[lang].strip() for lang in ("fr", "ar", "en")), (name, key)


@pytest.mark.parametrize("name", FLAT)
def test_every_flat_table_has_english(name):
    assert all(FLAT[name][lang].strip() for lang in ("fr", "ar", "en")), name


def test_alternative_covers_every_proc_or_key():
    assert set(labels.ALTERNATIVE) == set(get_args(AlternativeKey))


def test_alternative_french_is_the_proc_or_wording():
    assert labels.ALTERNATIVE["extend_offer_validity"]["fr"] == (
        "Vérifier avec le juriste la possibilité de demander aux soumissionnaires la prolongation de la "
        "validité de leurs offres (à confirmer).")
    assert labels.ALTERNATIVE["relaunch_consultation"]["fr"] == (
        "Préparer la relance de la consultation si la prolongation n'est pas possible.")


def test_unkeyed_and_draft_label_english():
    assert labels.ALTERNATIVE_UNKEYED["en"].strip()
    assert labels.DRAFT_LABEL["en"] == "draft to validate"
    assert labels.DRAFT_LABEL["fr"] == "projet à valider"


def test_draft_label_french_equals_stored_draft_label():
    from modules.proc_drafts.contract import DRAFT_LABEL
    assert labels.DRAFT_LABEL["fr"] == DRAFT_LABEL


def test_english_labels_are_not_french():
    for name in ("STATUS", "STEP", "SAVE_STATUS", "SOLVER_STATUS", "RULE_KIND", "ALERT_LEVEL", "LEVER_NAME"):
        for key, entry in TABLES[name].items():
            if key not in ("OPTIMAL", "signature_date", "j60", "j90", "j120"):
                assert entry["en"] != entry["fr"], (name, key)


@pytest.mark.parametrize("language,expected", [("en", "en"), ("fr", "fr"), ("ar", "ar"), ("aeb", "ar"),
                                               ("arq", "fr"), ("", "fr"), ("de", "fr")])
def test_lang_of(language, expected):
    assert labels.lang_of(language) == expected


def test_languages_constant():
    assert labels.LANGUAGES == ("fr", "ar", "en")


def test_localise_risk_english_both_suffixes():
    assert labels.localise_risk(f"70 % ({SIMULATED})", "en") == "70 % (simulated)"
    assert labels.localise_risk(f"100 % ({OBSERVED})", "en") == "100 % (observed)"
    assert labels.localise_risk("70 %", "en") == "70 %"
    assert labels.localise_risk(f"70 % ({SIMULATED})", "fr") == f"70 % ({SIMULATED})"
    assert labels.localise_risk(f"70 % ({SIMULATED})", "ar") == f"70 % ({labels.SIMULATED_AR})"


def test_lot_label_english():
    assert labels.lot_label(5, "5", "en") == "tender 5"
    assert labels.lot_label(5, "5.2", "en") == "tender 5, lot 2"
    assert labels.lot_label(5, "5.2", "fr") == "AO 5, lot 2"


def test_save_action_text_english():
    assert labels.save_action_text("sign_within", None, 5, "en") == "sign within 5 days after the board"
    assert labels.save_action_text("report_by", None, None, "en") == "evaluation report : date not specified"
