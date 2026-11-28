import pytest
from pydantic import ValidationError

from modules.dalila_sources import contract
from modules.dalila_sources.contract import (
    DecisionConflict, DecisionNotRecorded, DocumentNotFound, SourceConfigInvalid, SourcesError, SourceSpec,
)

GOOD = {"id": "src-1", "url": "https://www.example.org/a", "kind": "html", "title": "A"}


def spec(**changes):
    return SourceSpec(**{**GOOD, **changes})


def test_source_spec_accepts_http_and_https():
    assert spec(url="http://www.example.org/a").url == "http://www.example.org/a"
    assert spec().level == "public"
    assert spec(level="internal").level == "internal"


@pytest.mark.parametrize("url", [
    "ftp://www.example.org/a", "file:///etc/passwd", "javascript:alert(1)", "https:///nohost", "www.example.org/a", "",
])
def test_source_spec_refuses_other_schemes_and_unknown_fields(url):
    with pytest.raises(ValidationError):
        spec(url=url)


def test_source_spec_refuses_unknown_fields_and_bad_values():
    with pytest.raises(ValidationError):
        SourceSpec(**GOOD, extra="x")
    for changes in ({"kind": "doc"}, {"level": "secret"}, {"title": ""}, {"title": "t" * 201}):
        with pytest.raises(ValidationError):
            spec(**changes)
    assert spec(title="t" * 200)


def test_source_spec_is_frozen():
    with pytest.raises(ValidationError):
        spec().id = "other"


def test_source_id_pattern_boundaries():
    assert spec(id="a" * 64).id == "a" * 64
    for bad in ("a" * 65, "Abc", "ABC", "-abc", "_abc", "a b", "a.b", ""):
        with pytest.raises(ValidationError):
            spec(id=bad)
    assert spec(id="0a_b-c")


def test_errors_carry_no_content():
    assert str(SourceConfigInvalid("bad_entry", 2)) == "bad_entry (entry 2)"
    assert str(SourceConfigInvalid("bad_yaml")) == "bad_yaml"
    assert str(DocumentNotFound("42")) == "document not found: 42"
    assert str(DecisionConflict("superseded")) == "superseded"
    assert str(DecisionNotRecorded()) == ""
    for error in (SourceConfigInvalid("x"), DocumentNotFound("1"), DecisionConflict("inactive"), DecisionNotRecorded()):
        assert isinstance(error, SourcesError)


@pytest.fixture
def no_service(monkeypatch):
    """Any call that reaches the skeletons would fail the test: argument validation must come first."""
    def boom(*args, **kwargs):
        raise AssertionError("the service was called")
    from modules.dalila_sources import review, service
    for name in ("run_sources", "list_sources", "list_runs", "list_documents", "get_document", "health"):
        monkeypatch.setattr(service, name, boom)
    monkeypatch.setattr(review, "decide_document", boom)


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_limits_are_validated(no_service, limit):
    with pytest.raises(ValueError):
        contract.list_runs(limit)


@pytest.mark.parametrize("limit", [0, 201])
def test_document_limit_is_validated(no_service, limit):
    with pytest.raises(ValueError):
        contract.list_documents("flagged", limit)


def test_limits_at_the_bounds_reach_the_service(monkeypatch):
    from modules.dalila_sources import service
    seen = []
    monkeypatch.setattr(service, "list_runs", lambda limit: seen.append(("runs", limit)) or [])
    monkeypatch.setattr(service, "list_documents", lambda state, limit: seen.append((state, limit)) or [])
    contract.list_runs(1)
    contract.list_runs(100)
    contract.list_documents(None, 1)
    contract.list_documents("rejected", 200)
    assert seen == [("runs", 1), ("runs", 100), (None, 1), ("rejected", 200)]


@pytest.mark.parametrize("trigger", ["", "cron", "MANUAL", None])
def test_bad_trigger_is_refused(no_service, trigger):
    with pytest.raises(ValueError):
        contract.run_sources(trigger)


@pytest.mark.parametrize("state", ["open", "READY", ""])
def test_bad_state_is_refused(no_service, state):
    with pytest.raises(ValueError):
        contract.list_documents(state)


@pytest.mark.parametrize("decided_by", ["", "   ", "\t\n", None])
def test_blank_decided_by_is_refused(no_service, decided_by):
    with pytest.raises(ValueError):
        contract.decide_document("1", "confirmed", decided_by)


BAD_REVIEWERS = ["a\nb", "a\x00b", "a\rb", "a\x7fb", "a\u200bb", "a\u202eb", "x" * 101]


@pytest.mark.parametrize("decided_by", BAD_REVIEWERS)
def test_unsafe_reviewer_is_refused(no_service, decided_by):
    with pytest.raises(ValueError):
        contract.decide_document("1", "confirmed", decided_by)


def test_reviewer_length_boundary():
    contract.check_reviewer("x" * 100)
    with pytest.raises(ValueError):
        contract.check_reviewer("x" * 101)


@pytest.mark.parametrize("decision", ["", "approved", "Confirmed", None])
def test_bad_decision_is_refused(no_service, decision):
    with pytest.raises(ValueError):
        contract.decide_document("1", decision, "someone")
