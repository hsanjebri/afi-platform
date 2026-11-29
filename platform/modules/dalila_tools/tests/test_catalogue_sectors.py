import pytest
from pydantic import ValidationError

from modules.dalila_tools import catalogue, contract
from modules.dalila_tools.models import ConfigError, ConfigRef, SectorOption
from modules.dalila_tools.tests.catalogue_helpers import citation, load

REF = ConfigRef(file="config/catalogue.yaml", digest="d", status="to_confirm")


def labels(*slugs, **over):
    return {s: {"fr": f"{s} fr", "ar": f"{s} ar"} for s in slugs} | over


def test_options_follow_file_order_with_both_labels(tmp_path):
    cat, _ = load(tmp_path, [], sectors=["zeta", "alpha"],
                  sector_labels={"alpha": {"fr": "Alpha", "ar": "ألفا"}, "zeta": {"fr": "Zeta", "ar": "زيتا"}})
    with catalogue.use_catalogue(cat, REF):
        assert contract.incentive_sector_options() == (
            SectorOption(slug="zeta", label_fr="Zeta", label_ar="زيتا"),
            SectorOption(slug="alpha", label_fr="Alpha", label_ar="ألفا"))
        assert contract.incentive_sectors() == ("zeta", "alpha")


@pytest.mark.parametrize("sector_labels", [{}, {"alpha": {"fr": "Alpha"}}, {"alpha": {"ar": "ألفا"}}])
def test_slug_without_labels_refused(tmp_path, sector_labels):
    with pytest.raises(ConfigError, match="sector_labels"):
        load(tmp_path, [], sectors=["alpha"], sector_labels=sector_labels)


def test_label_for_unknown_slug_refused(tmp_path):
    with pytest.raises(ConfigError, match="sector_labels"):
        load(tmp_path, [], sectors=["alpha"], sector_labels=labels("alpha", beta=labels("beta")["beta"]))


@pytest.mark.parametrize("slug", ["other", "not_asked"])
def test_reserved_slugs_refused(tmp_path, slug):
    with pytest.raises(ConfigError, match="reserved"):
        load(tmp_path, [], sectors=[slug], sector_labels=labels(slug))


def test_slug_of_32_chars_ok_33_refused(tmp_path):
    ok = "a" * 32
    cat, _ = load(tmp_path, [], sectors=[ok], sector_labels=labels(ok))
    assert cat.sectors == [ok]
    bad = "a" * 33
    with pytest.raises(ConfigError, match="sectors"):
        load(tmp_path, [], sectors=[bad], sector_labels=labels(bad))


@pytest.mark.parametrize("lang", ["fr", "ar"])
def test_empty_label_refused(tmp_path, lang):
    with pytest.raises(ConfigError, match="sector_labels"):
        load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": "A", "ar": "ب"} | {lang: ""}})


@pytest.mark.parametrize("blank", ["   ", " \t\n"])
def test_blank_label_refused_after_strip(tmp_path, blank):
    with pytest.raises(ConfigError, match="sector_labels"):
        load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": blank, "ar": "ب"}})


def test_label_is_stripped(tmp_path):
    cat, _ = load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": "  Alpha ", "ar": " ألفا\n"}})
    assert cat.sector_labels["alpha"].fr == "Alpha" and cat.sector_labels["alpha"].ar == "ألفا"


def test_label_of_60_chars_ok_61_refused(tmp_path):
    cat, _ = load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": f" {'x' * 60} ", "ar": "ب" * 60}})
    assert len(cat.sector_labels["alpha"].fr) == 60
    with pytest.raises(ConfigError, match="sector_labels"):
        load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": "x" * 61, "ar": "ب"}})
    with pytest.raises(ConfigError, match="sector_labels"):
        load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": "x", "ar": "ب" * 61}})


def test_sector_option_is_frozen_and_forbids_extra():
    option = SectorOption(slug="a", label_fr="A", label_ar="ب")
    with pytest.raises(ValidationError):
        option.slug = "b"
    with pytest.raises(ValidationError):
        SectorOption(slug="a", label_fr="A", label_ar="ب", extra="x")


def test_real_catalogue_has_no_sector_options():
    assert contract.incentive_sector_options() == ()
    assert contract.incentive_sectors() == ()


def test_citation_without_its_rule_kind_refused(tmp_path):
    with pytest.raises(ConfigError, match="go together"):
        load(tmp_path, [], sectors=["alpha"],
             sector_labels={"alpha": {"fr": "A", "ar": "ب", "citation": citation()}})


def test_rule_kind_without_a_citation_refused(tmp_path):
    with pytest.raises(ConfigError, match="go together"):
        load(tmp_path, [], sectors=["alpha"], sector_labels={"alpha": {"fr": "A", "ar": "ب", "label": "legal"}})
