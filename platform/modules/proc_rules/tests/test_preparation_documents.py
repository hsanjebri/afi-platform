import copy

import pytest

from modules.proc_rules.adapters.yaml_catalogue import Catalogue, catalogue_problems
from modules.proc_rules.contract import PreparationDocument, preparation_documents
from modules.proc_rules.tests.helpers import real_catalogue

COMMON = ["avis_appel_offres", "cahier_clauses_administratives", "cahier_clauses_techniques"]
TAIL = ["estimation_confidentielle", "inscription_plan_previsionnel", "engagement_credit_ligne_budgetaire"]
EXPECTED = {
    "works": [*COMMON, "bordereau_prix_detail_estimatif", *TAIL],
    "supplies": [*COMMON, "bordereau_prix_detail_estimatif", *TAIL],
    "services": [*COMMON, "bordereau_prix_detail_estimatif", *TAIL],
    "studies": [*COMMON, "termes_de_reference", *TAIL],
}


@pytest.mark.parametrize("nature", list(EXPECTED))
def test_list_per_nature(nature):
    assert [d.doc for d in preparation_documents(nature)] == EXPECTED[nature]


def test_studies_get_terms_of_reference_not_bpu():
    docs = [d.doc for d in preparation_documents("studies")]
    assert "termes_de_reference" in docs and "bordereau_prix_detail_estimatif" not in docs
    for nature in ("works", "supplies", "services"):
        assert "termes_de_reference" not in [d.doc for d in preparation_documents(nature)]


def test_null_article_is_to_confirm():
    for nature in EXPECTED:
        for d in preparation_documents(nature):
            assert isinstance(d, PreparationDocument)
            assert d.article is None and d.version is None
            assert d.flags == ["to_confirm"] and d.status == "to_confirm" and d.kind == "recommendation"


def test_unknown_nature_raises():
    for nature in ("", "travaux", "Works", None):
        with pytest.raises(ValueError):
            preparation_documents(nature)  # type: ignore[arg-type]


def test_shipped_catalogue_has_no_document_problem():
    assert [p for p in catalogue_problems(real_catalogue()) if p.startswith("preparation_documents")] == []


def _with_documents(documents) -> Catalogue:
    data = copy.deepcopy(real_catalogue().data)
    data["preparation_documents"]["documents"] = documents
    return Catalogue(data)


def test_catalogue_problems_reject_legal_without_article():
    cat = _with_documents([{"doc": "x", "natures": ["works"], "kind": "legal", "citation": {"text": "decree", "article": None}}])
    assert catalogue_problems(cat) == ["preparation_documents.x: a legal document needs an article"]
    ok = _with_documents([{"doc": "x", "natures": ["works"], "kind": "legal", "citation": {"text": "decree", "article": "42"}}])
    assert catalogue_problems(ok) == []


def test_catalogue_problems_reject_nameless_and_unknown_nature_and_kind():
    cat = _with_documents([{"natures": ["works"]}, {"doc": "y", "natures": ["goods"]},
                           {"doc": "z", "natures": ["works"], "kind": "magic"}])
    problems = catalogue_problems(cat)
    assert any("doc is missing" in p for p in problems)
    assert any(p.startswith("preparation_documents.y: natures") for p in problems)
    assert any(p.startswith("preparation_documents.z: kind") for p in problems)


def test_confirmed_document_carries_article_and_version():
    cat = _with_documents([
        {"doc": "avis", "natures": ["works", "supplies"], "kind": "legal", "status": "active",
         "citation": {"text": "decree", "article": "61", "version": "v2"}},
        {"doc": "cahier", "natures": ["supplies"], "citation": {"text": "decree", "article": "62"}},  # no version: unconfirmed
        {"doc": "tdr", "natures": ["studies"]},
    ])
    avis, cahier = preparation_documents("supplies", cat)
    assert (avis.article, avis.version, avis.kind, avis.status, avis.flags) == ("61", "v2", "legal", "active", [])
    assert (cahier.article, cahier.version, cahier.flags) == ("62", None, ["to_confirm"])
    assert [d.doc for d in preparation_documents("studies", cat)] == ["tdr"]
    assert preparation_documents("services", cat) == []
