"""Counts only, on a database built by the import command (read only). Skips when there is none; no Java: fake reasoner."""
import pytest
from rdflib import Literal, URIRef
from sqlalchemy import text

from kernel.db import db_available, get_engine
from modules.dalila_data import contract as data
from modules.dalila_ontology import service
from modules.dalila_ontology.abox import DalilaReader
from modules.dalila_ontology.contract import NAMESPACE, ConsistencyReport

pytestmark = pytest.mark.dalila_dump


@pytest.fixture(scope="module")
def imported():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with get_engine().connect() as conn:
        if conn.execute(text("SELECT to_regclass('dalila_data.import_runs')")).scalar_one() is None:
            pytest.skip("dalila_data is not migrated in the configured database")
    if data.last_import() is None:
        pytest.skip("no Dalila import in the configured database")


def _consistent(graph):
    return ConsistencyReport(consistent=True, reasoner="hermit", seconds=0.0)


def test_check_completes_and_counts_add_up(imported):
    assert service.check(reasoner=_consistent).consistent is True
    built = service._assemble(None)
    zones = DalilaReader().zones()
    assert built.counts.zones == len(zones) == len(data.list_zones(visible_only=True))
    read_ids = {a.amenity_id for z in zones for a in z.amenities}
    mapped = {int(o) for o in built.graph.objects(None, URIRef(NAMESPACE + "amenityId")) if isinstance(o, Literal)}
    assert built.counts.amenity_ids_unmapped + len(mapped) == len(read_ids)
