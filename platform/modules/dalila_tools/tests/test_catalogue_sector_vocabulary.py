"""The investor sector vocabulary: bounded slug, `other` reserved, French and Arabic labels, file order."""
import pytest

from modules.dalila_tools.models import ConfigError
from modules.dalila_tools.tests.catalogue_helpers import load, sector


def _load(tmp_path, *items):
    return load(tmp_path, [], sector_labels=list(items))[0]


def test_sector_labels_key_loads(tmp_path):
    cat = _load(tmp_path, sector("textile", label_fr="Textile", label_ar="نسيج"))
    [item] = cat.sector_labels
    assert (item.slug, item.label_fr, item.label_ar, item.label) == ("textile", "Textile", "نسيج", "legal")
    assert item.citation.text_id == "fictif-decret-achats"


def test_slug_of_31_chars_accepted(tmp_path):
    assert _load(tmp_path, sector("a" * 31)).sectors == ["a" * 31]


def test_slug_of_32_chars_accepted(tmp_path):
    assert _load(tmp_path, sector("a" * 32)).sectors == ["a" * 32]


def test_slug_of_33_chars_refused(tmp_path):
    with pytest.raises(ConfigError, match="at most 32"):
        _load(tmp_path, sector("a" * 33))


def test_slug_other_refused(tmp_path):
    with pytest.raises(ConfigError, match="reserved"):
        _load(tmp_path, sector("other"))


def test_slug_other_prefix_accepted(tmp_path):
    assert _load(tmp_path, sector("other_services")).sectors == ["other_services"]


def test_duplicate_slug_refused(tmp_path):
    with pytest.raises(ConfigError, match="unique"):
        _load(tmp_path, sector("textile"), sector("textile"))


@pytest.mark.parametrize("field", ["label_fr", "label_ar"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_label_refused(tmp_path, field, blank):
    with pytest.raises(ConfigError, match="blank"):
        _load(tmp_path, sector("textile", **{field: blank}))


@pytest.mark.parametrize("field", ["label_fr", "label_ar", "citation", "label"])
def test_missing_field_refused(tmp_path, field):
    item = sector("textile")
    del item[field]
    with pytest.raises(ConfigError, match=field):
        _load(tmp_path, item)


def test_stale_sectors_key_refused(tmp_path):
    with pytest.raises(ConfigError, match="sectors"):
        load(tmp_path, [], sectors=["textile"])


def test_file_order_preserved(tmp_path):
    assert _load(tmp_path, sector("zeta"), sector("alpha"), sector("mid")).sectors == ["zeta", "alpha", "mid"]
