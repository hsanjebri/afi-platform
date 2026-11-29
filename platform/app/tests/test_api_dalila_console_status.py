"""The read-only status views of the Dalila admin console (#39): sources, ontology, engines, languages."""
import os
from typing import get_args

import pytest
from fastapi.testclient import TestClient

from app.api import app
from kernel.config import InferenceSettings, Settings
from modules.dalila_conversation import contract as conversation
from modules.dalila_ontology import contract as ontology
from modules.dalila_ontology.contract import Concept, OntologyVersion, StoreUnavailable
from modules.dalila_sources import contract as sources
from modules.identity.testing import signed_in_client
from modules.inference import runtime as rtmod

READERS = ["dalila_admin", "afi_agent"]
OTHERS = ["procurement_officer", "legal_admin", "super_admin", "director_general"]
PATHS = ["/dalila/sources", "/dalila/ontology", "/inference/engines", "/dalila/conversation/languages"]


@pytest.fixture(autouse=True)
def world(monkeypatch):
    for name in list(os.environ):  # a developer's real keys must not decide what these tests see
        if name.startswith(("LUNAROUTE", "OLLAMA", "ANTHROPIC", "OPENAI", "COHERE", "TAPRA", "AZURE_SPEECH")):
            monkeypatch.delenv(name)
    monkeypatch.setattr(sources, "list_sources", lambda: [])
    monkeypatch.setattr(ontology, "version", lambda: OntologyVersion(sha256="a" * 64, source_import_run="run-1"))
    kw = dict(cache_enabled=False, meter="memory")
    rt = rtmod.build_runtime(Settings(_env_file=None, inference=InferenceSettings(_env_file=None, **kw)))
    with rtmod.use_runtime(rt):
        yield
    rtmod.shutdown(rt)


def concept(kind, iri, class_iri=None):
    return Concept(iri=iri, kind=kind, class_iri=class_iri, pref_labels={}, alt_labels=[], zone_code=None,
                   tool_kind=None, service_category=None, amenity_ids=[])


@pytest.mark.parametrize("role", READERS)
@pytest.mark.parametrize("path", PATHS)
def test_readers_see_every_status_view(monkeypatch, role, path):
    monkeypatch.setattr(ontology, "concepts", lambda: [])
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("role", OTHERS)
@pytest.mark.parametrize("path", PATHS)
def test_other_roles_are_refused(monkeypatch, role, path):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.get(path).status_code == 403


@pytest.mark.parametrize("path", PATHS)
def test_anonymous_is_401(path):
    assert TestClient(app, base_url="https://testserver").get(path).status_code == 401


def test_afi_agent_reads_the_sources_list_but_nothing_else_of_it(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["afi_agent"])
    assert client.get("/dalila/sources").status_code == 200
    assert client.get("/dalila/sources/runs").status_code == 403
    assert client.get("/dalila/sources/documents").status_code == 403
    assert client.get("/dalila/sources/documents/abc").status_code == 403
    assert client.post("/dalila/sources/documents/abc/decision", json={"decision": "confirmed"}).status_code == 403


def test_dalila_admin_keeps_the_review_routes(monkeypatch):
    monkeypatch.setattr(sources, "list_runs", lambda limit: [])
    client, _ = signed_in_client(app, monkeypatch, ["dalila_admin"])
    assert client.get("/dalila/sources/runs").status_code == 200


def test_languages_equal_the_language_type(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["afi_agent"])
    assert client.get("/dalila/conversation/languages").json() == list(get_args(conversation.Lang))


def test_engines_have_no_secret_field(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["afi_agent"])
    body = client.get("/inference/engines").json()
    assert body and all(set(row) == {"task", "operation", "model", "provider", "configured", "local_only"}
                        for row in body)


def test_ontology_summary_counts_by_class_and_is_read_only(monkeypatch):
    iri = ontology.NAMESPACE
    monkeypatch.setattr(ontology, "concepts", lambda: [
        concept("class", iri + "Zone"), concept("class", iri + "Lot"),
        concept("individual", "z1", iri + "Zone"), concept("individual", "z2", iri + "Zone"),
        concept("individual", "g1", iri + "Governorate"),
    ])
    client, _ = signed_in_client(app, monkeypatch, ["afi_agent"])
    body = client.get("/dalila/ontology").json()
    assert (body["loaded"], body["classes"], body["individuals"], body["read_only"]) == (True, 2, 3, True)
    assert body["individuals_by_class"] == {"Governorate": 1, "Zone": 2}
    assert body["sha256"] == "a" * 64
    assert client.post("/dalila/ontology", json={}).status_code in (403, 405)


def test_ontology_not_loaded_and_store_down(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["afi_agent"])
    monkeypatch.setattr(ontology, "version", lambda: None)
    assert client.get("/dalila/ontology").json()["loaded"] is False

    def down():
        raise StoreUnavailable("x")

    monkeypatch.setattr(ontology, "version", down)
    response = client.get("/dalila/ontology")
    assert (response.status_code, response.json()["detail"]) == (503, {"reason": "ontology_unavailable"})
