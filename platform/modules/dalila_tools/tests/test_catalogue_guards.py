"""Guards the catalogue enforces in code, so that they do not rest on a sentence of the README."""
import pytest

from modules.dalila_tools.models import ConfigError
from modules.dalila_tools.tests.catalogue_helpers import cond, entry, load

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
