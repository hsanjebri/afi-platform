"""read_facts() over the dalila_data synthetic set, in a temporary database."""
import pytest

from kernel import migrations
from kernel.config import get_settings
from kernel.db import db_available, get_engine
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_data import contract as data
from modules.dalila_ontology.abox import load_synthetic_input, read_facts
from modules.dalila_ontology.graph import build_graph
from modules.dalila_ontology.vocabulary import load_vocabulary
from modules.dalila_tools import contract as tools

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


@pytest.fixture
def synthetic_database(monkeypatch):
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            data.load_synthetic(engine)
            monkeypatch.setenv("DATABASE_URL", url)
            get_settings.cache_clear()
            get_engine.cache_clear()
            yield
        finally:
            get_engine.cache_clear()
            get_settings.cache_clear()
            engine.dispose()


def test_read_facts_matches_the_shipped_synthetic_input(synthetic_database):
    facts = read_facts()
    expected = load_synthetic_input().facts
    assert facts.source_import_run
    assert facts.zones == expected.zones  # visible zones only (2 and 6 are hidden), both name tags present
    assert all(z.name_fr and z.name_ar for z in facts.zones)


def test_services_map_when_the_tools_configuration_knows_them(synthetic_database):
    facts = read_facts()
    categories = tools.service_categories()
    built = build_graph(load_vocabulary(), facts, tools.amenity_kinds(), categories)
    wanted = {c for z in facts.zones for c in z.service_categories}
    curated = set(load_vocabulary().individuals[c].service_category for c in categories
                  if c in load_vocabulary().individuals)
    assert built.counts.service_categories_unmapped == len({c for c in wanted if c not in curated})
    assert ("hospital" in curated) == ("hospital" not in {c for c in wanted if c not in curated})
    assert built.counts.amenity_ids_unmapped == len({a.amenity_id for z in facts.zones for a in z.amenities
                                                     if a.amenity_id not in tools.amenity_kinds()})
