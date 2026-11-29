import re

from modules.dalila_tools import catalogue
from modules.dalila_tools import config as tools_config
from modules.dalila_tools.catalogue import Catalogue
from modules.dalila_tools.models import ConfigRef
from modules.dalila_tools import contract
from modules.dalila_tools.tests.catalogue_helpers import sector


def test_amenity_kinds_match_config_file():
    kinds = contract.amenity_kinds()
    assert kinds
    assert all(isinstance(k, int) and k > 0 for k in kinds)
    assert all(re.fullmatch(r"^[a-z][a-z_]*$", v) for v in kinds.values())
    cfg, _ = tools_config.load_config()
    assert kinds == cfg.amenities.kinds


def test_service_categories_unique_and_ordered():
    categories = contract.service_categories()
    assert isinstance(categories, tuple) and categories
    assert len(set(categories)) == len(categories)
    cfg, _ = tools_config.load_config()
    assert list(categories) == cfg.services.categories


def test_returned_values_are_copies():
    kinds = contract.amenity_kinds()
    kinds[999999] = "mutated"
    kinds.clear()
    assert contract.amenity_kinds() and 999999 not in contract.amenity_kinds()
    first = contract.service_categories()
    assert contract.service_categories() == first


REF = ConfigRef(file="config/catalogue.yaml", digest="d", status="to_confirm")


def _catalogue(*slugs):
    return Catalogue(status="to_confirm", sector_labels=[sector(slug) for slug in slugs])


def test_incentive_sectors_derived_from_labels_in_file_order():
    with catalogue.use_catalogue(_catalogue("textile", "agro", "industrie"), REF):
        sectors = contract.incentive_sectors()
    assert isinstance(sectors, tuple) and sectors == ("textile", "agro", "industrie")


def test_sector_labels_in_file_order_with_both_languages_and_source():
    with catalogue.use_catalogue(_catalogue("textile", "agro"), REF):
        labels = contract.sector_labels()
    assert [item.slug for item in labels] == ["textile", "agro"]
    assert all(item.label_fr and item.label_ar and item.citation.article for item in labels)


def test_sector_labels_returns_a_copy():
    cat = _catalogue("textile")
    with catalogue.use_catalogue(cat, REF):
        first = contract.sector_labels()
        assert isinstance(first, tuple)
        cat.sector_labels.append(cat.sector_labels[0].model_copy(update={"slug": "later"}))
        assert [item.slug for item in first] == ["textile"]
        assert [item.slug for item in contract.sector_labels()] == ["textile", "later"]


def test_shipped_catalogue_without_sectors_gives_an_empty_tuple():
    with catalogue.use_catalogue(Catalogue(status="to_confirm"), REF):
        assert contract.incentive_sectors() == () and contract.sector_labels() == ()
