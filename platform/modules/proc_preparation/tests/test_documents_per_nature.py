"""The documents to prepare, per nature, from the catalogue's section; no article is invented."""
import pytest

from modules.proc_preparation.contract import prepare
from modules.proc_preparation.tests.preparation_helpers import full_input

COMMON_HEAD = ["avis_appel_offres", "cahier_clauses_administratives", "cahier_clauses_techniques"]
COMMON_TAIL = ["estimation_confidentielle", "inscription_plan_previsionnel", "engagement_credit_ligne_budgetaire"]
EXPECTED = {
    "works": [*COMMON_HEAD, "bordereau_prix_detail_estimatif", *COMMON_TAIL],
    "supplies": [*COMMON_HEAD, "bordereau_prix_detail_estimatif", *COMMON_TAIL],
    "services": [*COMMON_HEAD, "bordereau_prix_detail_estimatif", *COMMON_TAIL],
    "studies": [*COMMON_HEAD, "termes_de_reference", *COMMON_TAIL],
}


def documents(nature, language="fr"):
    return prepare(full_input(nature=nature, it=False, language=language)).documents


@pytest.mark.parametrize("nature", sorted(EXPECTED))
def test_documents_per_nature(nature):
    assert [d.doc for d in documents(nature)] == EXPECTED[nature]


def test_studies_get_terms_of_reference_not_the_price_schedule():
    docs = [d.doc for d in documents("studies")]
    assert "termes_de_reference" in docs and "bordereau_prix_detail_estimatif" not in docs


@pytest.mark.parametrize("nature", sorted(EXPECTED))
def test_every_document_without_an_article_is_to_confirm(nature):
    for item in documents(nature):
        assert item.article is None and item.version is None
        assert "to_confirm" in item.flags and item.label == "recommendation"


@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_every_document_has_a_title_in_the_answer_language(language):
    for item in documents("supplies", language):
        assert item.title and item.title != item.doc
    if language == "ar":
        assert all(any("؀" <= c <= "ۿ" for c in d.title) for d in documents("supplies", "ar"))
