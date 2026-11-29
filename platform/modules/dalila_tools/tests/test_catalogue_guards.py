"""Guards the catalogue enforces in code, so that they do not rest on a sentence of the README."""
import pytest

from modules.dalila_tools.catalogue import evaluate
from modules.dalila_tools.models import ConfigError, ProjectProfileInput
from modules.dalila_tools.tests.catalogue_helpers import cond, entry, load, only, sector

ZONE_CODE_FIELDS = ("zone.regional_development", "zone.zone_type")


@pytest.mark.parametrize("field", ZONE_CODE_FIELDS)
def test_regional_development_condition_refused_on_active_entry(tmp_path, field):
    with pytest.raises(ConfigError, match="AFI") as err:
        load(tmp_path, [entry(conditions=[cond(field, "eq", 1)])])
    assert field in str(err.value) and "e1" in str(err.value)


@pytest.mark.parametrize("field", ZONE_CODE_FIELDS)
def test_zone_type_condition_refused_on_to_confirm_entry(tmp_path, field):
    with pytest.raises(ConfigError, match="AFI"):
        load(tmp_path, [entry(status="to_confirm", citation=None, conditions=[cond(field, "gte", 1)])])


def test_zone_code_condition_refused_when_mixed_with_an_allowed_one(tmp_path):
    with pytest.raises(ConfigError, match="AFI"):
        load(tmp_path, [entry(conditions=[cond("zone.governorate_id", "eq", 5), cond("zone.zone_type", "eq", 1)])])


@pytest.mark.parametrize("field", ZONE_CODE_FIELDS)
def test_zone_code_condition_allowed_on_inactive_entry(tmp_path, field):
    cat, _ = load(tmp_path, [entry(status="inactive", citation=None, conditions=[cond(field, "eq", 1)])])
    assert cat.entries[0].conditions[0].field == field


def test_governorate_condition_still_allowed(tmp_path):
    cat, _ = load(tmp_path, [entry(conditions=[cond("zone.governorate_id", "in", [5, 6])])])
    assert cat.entries[0].conditions[0].value == [5, 6]


# ---- the closed sector vocabulary ------------------------------------------------------------------------------

SECTORS = ["industrie", "textile"]
SECTOR_LABELS = [sector(slug) for slug in SECTORS]
SECTOR_CONDITIONS = {
    "eq": cond("project.sector", "eq", "textile"),
    "ne": cond("project.sector", "ne", "textile"),
    "in": cond("project.sector", "in", ["textile"]),
    "not_in": cond("project.sector", "not_in", ["industrie"]),
}


@pytest.mark.parametrize("condition", [
    cond("project.sector", "eq", "inconnu"),
    cond("project.sector", "ne", "inconnu"),
    cond("project.sector", "in", ["textile", "inconnu"]),
    cond("project.sector", "not_in", ["inconnu"]),
])
def test_sector_condition_value_outside_vocabulary_refused(tmp_path, condition):
    with pytest.raises(ConfigError, match="vocabulary") as err:
        load(tmp_path, [entry(conditions=[condition])], sector_labels=SECTOR_LABELS)
    assert "inconnu" not in str(err.value)
    load(tmp_path, [entry(conditions=[cond("project.sector", "eq", "textile")])], sector_labels=SECTOR_LABELS)


def test_empty_vocabulary_refuses_any_sector_condition(tmp_path):
    with pytest.raises(ConfigError, match="vocabulary"):
        load(tmp_path, [entry(conditions=[cond("project.sector", "eq", "textile")])])
    with pytest.raises(ConfigError, match="vocabulary"):
        load(tmp_path, [entry(conditions=[cond("project.sector", "eq", "textile")])], sector_labels=[])


@pytest.mark.parametrize("sectors", [
    ["textile", "textile"], ["Textile"], ["1textile"], ["tex tile"], ["textile-bis"], [""], [" textile"], ["texé"],
])
def test_duplicate_or_malformed_sector_slug_refused(tmp_path, sectors):
    with pytest.raises(ConfigError, match="sector"):
        load(tmp_path, [], sector_labels=[sector(slug) for slug in sectors])


def test_well_formed_sector_slugs_load_in_file_order(tmp_path):
    cat, _ = load(tmp_path, [], sector_labels=[sector(s) for s in ["textile", "agro_industrie", "t2"]])
    assert cat.sectors == ["textile", "agro_industrie", "t2"]


@pytest.mark.parametrize("raw", ["industrie", "  Industrie ", "INDUSTRIE", "\tindustrie\n"])
def test_profile_sector_folded_case_and_spaces(tmp_path, raw):
    cat = only(tmp_path, conditions=[cond("project.sector", "eq", "industrie")], sectors=SECTORS)
    done = evaluate(ProjectProfileInput(sector=raw), "incentive", cat)[0]
    assert done.checks[0].outcome == "met" and done.checks[0].actual == "industrie"
    assert done.outcome == "applies"


@pytest.mark.parametrize("op", ["eq", "ne", "in", "not_in"])
@pytest.mark.parametrize("raw", ["inconnu", "indus", "   ", ""])
def test_profile_sector_outside_vocabulary_is_undetermined_for_eq_ne_in_not_in(tmp_path, op, raw):
    cat = only(tmp_path, conditions=[SECTOR_CONDITIONS[op]], sectors=SECTORS)
    done = evaluate(ProjectProfileInput(sector=raw), "incentive", cat)[0]
    assert done.checks[0].outcome == "unknown" and done.checks[0].actual is None
    assert done.outcome == "undetermined"


@pytest.mark.parametrize("op,expected", [("eq", "met"), ("ne", "not_met"), ("in", "met"), ("not_in", "met")])
def test_profile_sector_inside_vocabulary_is_compared(tmp_path, op, expected):
    cat = only(tmp_path, conditions=[SECTOR_CONDITIONS[op]], sectors=SECTORS)
    assert evaluate(ProjectProfileInput(sector="Textile"), "incentive", cat)[0].checks[0].outcome == expected


# ---- the unit of amounts ---------------------------------------------------------------------------------------

AMOUNT = cond("project.investment_amount", "gte", "1000000")


def test_amount_condition_without_unit_refused(tmp_path):
    with pytest.raises(ConfigError, match="amount_unit"):
        load(tmp_path, [entry(conditions=[AMOUNT])])


@pytest.mark.parametrize("unit", ["EUR", "KTND", "MTND", "tnd", "", "dinar"])
def test_amount_unit_other_than_tnd_refused(tmp_path, unit):
    with pytest.raises(ConfigError, match="amount_unit"):
        load(tmp_path, [entry(conditions=[AMOUNT])], amount_unit=unit)


def test_amount_condition_with_tnd_loads(tmp_path):
    cat, _ = load(tmp_path, [entry(conditions=[AMOUNT])], amount_unit="TND")
    assert cat.amount_unit == "TND"


def test_amount_unit_without_amount_condition_loads(tmp_path):
    assert load(tmp_path, [entry()], amount_unit="TND")[0].amount_unit == "TND"
    assert load(tmp_path, [entry()])[0].amount_unit is None
