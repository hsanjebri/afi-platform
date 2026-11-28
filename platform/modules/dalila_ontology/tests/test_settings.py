import pytest
from pydantic import ValidationError

from modules.dalila_ontology.settings import DalilaOntologySettings


def _make(**kwargs) -> DalilaOntologySettings:
    return DalilaOntologySettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("url", [
    "http://user:pw@fuseki:3030/ds",
    "http://user@fuseki:3030/ds",
    "http://fuseki:3030/ds?x=1",
    "http://fuseki:3030/ds#frag",
    "ftp://fuseki:3030/ds",
    "http:///ds",
    "fuseki:3030/ds",
])
def test_rejects_url_with_credentials_query_or_fragment(url):
    with pytest.raises(ValidationError):
        _make(fuseki_url=url)


@pytest.mark.parametrize("url, expected", [
    ("https://fuseki.example.invalid:3030/ds", "https://fuseki.example.invalid:3030/ds"),
    ("http://fuseki:3030/ds/", "http://fuseki:3030/ds"),
    ("http://fuseki:3030/ds///", "http://fuseki:3030/ds"),
])
def test_rejects_url_with_credentials_query_or_fragment_accepts_valid(url, expected):
    assert _make(fuseki_url=url).fuseki_url == expected


@pytest.mark.parametrize("field", [
    "query_timeout_s", "load_timeout_s", "health_timeout_s", "reasoner_timeout_s", "reasoner_memory_mb",
])
@pytest.mark.parametrize("value", [0, -1])
def test_rejects_non_positive_timeouts(field, value):
    with pytest.raises(ValidationError):
        _make(**{field: value})


def test_defaults(monkeypatch):
    for name in ("STORE", "FUSEKI_URL", "QUERY_TIMEOUT_S", "LOAD_TIMEOUT_S", "HEALTH_TIMEOUT_S",
                 "REASONER_TIMEOUT_S", "REASONER_MEMORY_MB"):
        monkeypatch.delenv(f"DALILA_ONTOLOGY_{name}", raising=False)
    s = _make()
    assert (s.store, s.fuseki_url) == ("fuseki", "http://fuseki:3030/ds")
    assert (s.query_timeout_s, s.load_timeout_s, s.health_timeout_s) == (10, 60, 2)
    assert (s.reasoner_timeout_s, s.reasoner_memory_mb) == (120, 1024)
