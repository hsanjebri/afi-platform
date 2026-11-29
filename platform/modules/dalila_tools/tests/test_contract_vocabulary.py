import re

from modules.dalila_tools import catalogue
from modules.dalila_tools import config as tools_config
from modules.dalila_tools.catalogue import Catalogue
from modules.dalila_tools.models import ConfigRef
from modules.dalila_tools import contract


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


def test_incentive_sectors_copy_in_file_order():
    cat = Catalogue(status="to_confirm", sectors=["textile", "agro", "industrie"],
                    sector_labels={s: {"fr": s, "ar": s} for s in ("textile", "agro", "industrie")})
    with catalogue.use_catalogue(cat, ConfigRef(file="config/catalogue.yaml", digest="d", status="to_confirm")):
        sectors = contract.incentive_sectors()
        cat.sectors.append("later")
        assert contract.incentive_sectors() == ("textile", "agro", "industrie", "later")
    assert isinstance(sectors, tuple) and sectors == ("textile", "agro", "industrie")


def test_shipped_catalogue_without_sectors_gives_an_empty_tuple():
    cat = Catalogue(status="to_confirm")
    with catalogue.use_catalogue(cat, ConfigRef(file="config/catalogue.yaml", digest="d", status="to_confirm")):
        assert contract.incentive_sectors() == ()
