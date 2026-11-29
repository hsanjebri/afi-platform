import hashlib
import re
import tomllib
from pathlib import Path

import pytest
import yaml

from modules.dalila_tools import config as cfgmod
from modules.dalila_tools.config import DEFAULT_PATH, load_config
from modules.dalila_tools.models import ConfigError

SERVICES = ["bank", "clinique", "college", "ecole", "faculte", "hospital", "hotel", "lycee", "parking", "poste",
            "restaurant"]


def _base() -> dict:
    return yaml.safe_load(DEFAULT_PATH.read_bytes())


def _write(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "tools.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _set(path_keys: tuple, value):
    def apply(data: dict) -> None:
        node = data
        for key in path_keys[:-1]:
            node = node[key]
        if value is _DELETE:
            del node[path_keys[-1]]
        else:
            node[path_keys[-1]] = value
    return apply


_DELETE = object()


def _kinds(change):
    def apply(data: dict) -> None:
        change(data["amenities"]["kinds"])
    return apply


def test_shipped_file_loads():
    cfg, ref = load_config()
    assert cfg.status == "to_confirm" and cfg.amenities.status == "to_confirm"
    assert ref.status == "to_confirm"
    assert ref.file == "config/tools.yaml"
    assert ref.digest == hashlib.sha256(DEFAULT_PATH.read_bytes()).hexdigest()
    assert cfg.amenities.kinds[1] == "airport" and cfg.amenities.kinds[2] == "port"
    assert cfg.amenities.kinds[3] == "station"
    assert cfg.amenities.amenity_id_for("airport") == 1
    assert cfg.amenities.amenity_id_for("nothing") is None
    assert cfg.amenities.distance_unit == "km"
    assert cfg.services.categories == SERVICES
    assert cfg.lots.area_column == "area_subdivided"
    assert (cfg.search.default_limit, cfg.search.max_limit) == (20, 200)
    assert (cfg.ranking.default_top, cfg.ranking.max_top) == (3, 20)


def test_amenity_mapping_is_the_one_of_the_plan():
    cfg, _ = load_config()
    assert cfg.amenities.kinds == {
        1: "airport", 2: "port", 3: "station", 4: "motorway", 5: "main_road", 6: "electricity",
        7: "drinking_water", 8: "natural_gas", 10: "maintenance", 11: "telephone", 12: "sanitation",
    }


BROKEN = {
    "unknown_key": (_set(("surprise",), 1), "surprise"),
    "unknown_nested_key": (_set(("search", "extra"), 1), "extra"),
    "bad_status": (_set(("status",), "active"), "status"),
    "bad_amenity_status": (_set(("amenities", "status"), "maybe"), "amenities.status"),
    "bad_area_column": (_set(("lots", "area_column"), "area_total"), "area_column"),
    "kind_given_twice": (_kinds(lambda k: k.update({13: "port"})), "amenities.kinds"),
    "amenity_id_zero": (_kinds(lambda k: k.update({0: "zero"})), "amenities.kinds"),
    "amenity_id_negative": (_kinds(lambda k: k.update({-4: "negative"})), "amenities.kinds"),
    "kind_capital": (_kinds(lambda k: k.update({3: "Station"})), "amenities.kinds"),
    "kind_digit": (_kinds(lambda k: k.update({3: "station2"})), "amenities.kinds"),
    "blank_unit": (_set(("amenities", "distance_unit"), "  "), "distance_unit"),
    "empty_categories": (_set(("services", "categories"), []), "services.categories"),
    "duplicate_categories": (_set(("services", "categories"), ["bank", "bank"]), "services.categories"),
    "weight_negative": (_set(("ranking", "criteria", "port", "weight"), "-0.1"), "ranking.criteria.port.weight"),
    "weight_not_a_number": (_set(("ranking", "criteria", "port", "weight"), "abc"), "ranking.criteria.port.weight"),
    "weight_float": (_set(("ranking", "criteria", "port", "weight"), 0.2), "ranking.criteria.port.weight"),
    "weight_too_precise": (_set(("ranking", "criteria", "area_fit", "weight"), "0.2000006"),
                           "ranking.criteria.area_fit.weight"),
    "weight_five_places": (_set(("ranking", "criteria", "area_fit", "weight"), "0.00001"),
                           "ranking.criteria.area_fit.weight"),
    "weight_nan": (_set(("ranking", "criteria", "station", "weight"), "NaN"), "ranking.criteria.station.weight"),
    "max_km_zero": (_set(("ranking", "criteria", "airport", "max_km"), "0"), "ranking.criteria.airport.max_km"),
    "criterion_missing": (_set(("ranking", "criteria", "station"), _DELETE), "ranking.criteria.station"),
    "criterion_extra": (_set(("ranking", "criteria", "ferry"), {"weight": "0.1", "max_km": "10"}), "ferry"),
    "box_min_ge_max": (_set(("services", "plausibility_box", "min_lon"), 12.0), "plausibility_box"),
    "box_outside_wgs84": (_set(("services", "plausibility_box", "max_lat"), 91.0), "plausibility_box"),
    "top_inverted": (_set(("ranking", "default_top"), 21), "ranking"),
    "limit_inverted": (_set(("search", "default_limit"), 201), "search"),
    "limit_zero": (_set(("search", "default_limit"), 0), "search"),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_broken_copy_is_refused_naming_the_key(tmp_path, name):
    change, key = BROKEN[name]
    data = _base()
    change(data)
    with pytest.raises(ConfigError) as caught:
        load_config(_write(tmp_path, data))
    assert key in str(caught.value)


def test_weights_summing_to_zero_are_refused(tmp_path):
    data = _base()
    for criterion in data["ranking"]["criteria"].values():
        criterion["weight"] = "0"
    with pytest.raises(ConfigError) as caught:
        load_config(_write(tmp_path, data))
    assert "ranking.criteria" in str(caught.value) and "sum" in str(caught.value)


def test_error_never_echoes_the_offending_value(tmp_path):
    data = _base()
    data["ranking"]["criteria"]["port"]["weight"] = "0.2000006"
    with pytest.raises(ConfigError) as caught:
        load_config(_write(tmp_path, data))
    assert "0.2000006" not in str(caught.value)


@pytest.mark.parametrize("weight", ["0.0001", "1", "0.25"])
def test_weight_precision_accepted(tmp_path, weight):
    data = _base()
    data["ranking"]["criteria"]["area_fit"]["weight"] = weight
    cfg, _ = load_config(_write(tmp_path, data))
    assert str(cfg.ranking.criteria.area_fit.weight) == weight


def test_missing_kind_mapping_is_allowed(tmp_path):
    data = _base()
    del data["amenities"]["kinds"][3]
    cfg, _ = load_config(_write(tmp_path, data))
    assert cfg.amenities.amenity_id_for("station") is None
    assert cfg.amenities.amenity_id_for("port") == 2


def test_digest_and_status_follow_the_file(tmp_path):
    data = _base()
    data["status"] = "confirmed"
    path = _write(tmp_path, data)
    _, ref = load_config(path)
    assert ref.status == "confirmed"
    assert ref.digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert ref.digest != load_config()[1].digest


@pytest.mark.parametrize("content", ["", "- a\n- b\n", "key: [unclosed", "!!python/object/apply:os.system ['true']"])
def test_not_a_mapping_or_unsafe_yaml_is_refused(tmp_path, content):
    path = tmp_path / "tools.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_missing_file_is_refused(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "absent.yaml")


def test_loader_uses_safe_load():
    source = Path(cfgmod.__file__).read_text(encoding="utf-8")
    assert re.search(r"yaml\.safe_load\(", source) and not re.search(r"yaml\.(?!safe_)load\(", source)


def test_package_data_ships_catalogue_texts():
    """A non-editable install must carry the texts: without them `current()` cannot resolve a citation."""
    pyproject = Path(__file__).parents[3] / "pyproject.toml"
    globs = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"][
        "modules.dalila_tools"]
    package = Path(cfgmod.__file__).parent
    shipped = {path for pattern in globs for path in package.glob(pattern)}
    assert package / "config" / "catalogue.yaml" in shipped
    assert package / "config" / "tools.yaml" in shipped
    assert set((package / "config" / "texts").glob("*.yaml")) <= shipped
    assert "config/texts/*.yaml" in globs
