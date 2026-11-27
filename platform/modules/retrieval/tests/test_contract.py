import pytest
from pydantic import ValidationError

from modules.retrieval import contract
from modules.retrieval.contract import *  # noqa: F403
from modules.retrieval.contract import Document, Hit, ModelRef, _SearchArgs

MARKER = "SECRETMARKER123"


def doc(**over):
    base = dict(id="d1", collection="proc_legal", source="decree.pdf", title="T", text="Some text.")
    base.update(over)
    return Document(**base)


def assert_no_marker(exc: ValidationError):
    for rendered in (str(exc), repr(exc), str(exc.errors()), exc.json()):
        assert MARKER not in rendered
    for e in exc.errors():
        assert len(e["loc"]) <= 1


def test_document_without_source_is_refused():
    with pytest.raises(ValidationError):
        Document(id="d1", collection="proc_legal", text="x")


@pytest.mark.parametrize("source", ["", "  "])
def test_blank_source_is_refused(source):
    with pytest.raises(ValidationError):
        doc(source=source)


@pytest.mark.parametrize("text", ["", " \n\t "])
def test_blank_text_is_refused(text):
    with pytest.raises(ValidationError):
        doc(text=text)


@pytest.mark.parametrize("field", ["id", "source", "title", "text"])
def test_nul_is_refused_in_string_fields(field):
    with pytest.raises(ValidationError):
        doc(**{field: "a\x00b"})


@pytest.mark.parametrize("field", ["citation", "metadata"])
@pytest.mark.parametrize("bad", [{"a\x00": 1}, {"a": "b\x00"}])
def test_nul_is_refused_in_mappings(field, bad):
    with pytest.raises(ValidationError):
        doc(**{field: bad})


def test_nul_is_refused_everywhere():
    # the cases above, plus the same checks on search arguments
    with pytest.raises(ValidationError):
        _SearchArgs(query="a\x00", collection="c", k=5)
    with pytest.raises(ValidationError):
        _SearchArgs(query="a", collection="c", k=5, filters={"a\x00": 1})
    with pytest.raises(ValidationError):
        _SearchArgs(query="a", collection="c", k=5, filters={"a": "b\x00"})


def test_bad_collection_name_is_refused():
    for bad in ("Upper", "1abc", "a" * 64, "", "has-dash"):
        with pytest.raises(ValidationError):
            doc(collection=bad)
    assert doc(collection="a" * 63).collection == "a" * 63


def test_id_length_bounds():
    assert doc(id="x" * 200)
    for bad in ("", "x" * 201, "  "):
        with pytest.raises(ValidationError):
            doc(id=bad)


def test_unknown_level_is_refused():
    with pytest.raises(ValidationError):
        doc(level="secret")


def test_unlabelled_document_is_confidential():
    assert doc().data_level() == "confidential"
    assert doc(level="public").data_level() == "public"


def test_citation_values_must_be_json_scalars():
    d = doc(citation={"s": "a", "i": 1, "f": 1.5, "b": True, "n": None})
    assert d.citation == {"s": "a", "i": 1, "f": 1.5, "b": True, "n": None}
    assert d.citation["b"] is True
    for bad in ([1], {"x": 1}):
        with pytest.raises(ValidationError):
            doc(citation={"k": bad})
        with pytest.raises(ValidationError):
            doc(metadata={"k": bad})


def test_citation_key_marker_never_in_validation_error():
    with pytest.raises(ValidationError) as ei:
        doc(citation={MARKER: []})
    assert_no_marker(ei.value)
    assert {e["loc"] for e in ei.value.errors()} == {("citation",)}


def test_metadata_key_marker_never_in_validation_error():
    with pytest.raises(ValidationError) as ei:
        doc(metadata={MARKER: []})
    assert_no_marker(ei.value)
    with pytest.raises(ValidationError) as ei:
        doc(metadata={MARKER + "\x00": 1})
    assert_no_marker(ei.value)


def test_text_marker_never_in_validation_error():
    with pytest.raises(ValidationError) as ei:
        doc(text=MARKER + "\x00")
    assert_no_marker(ei.value)
    with pytest.raises(ValidationError) as ei:
        doc(source=MARKER + "\ud800")
    assert_no_marker(ei.value)


def test_filter_key_marker_never_in_search_error(monkeypatch):
    from modules.retrieval import service

    def boom(*a, **k):
        raise AssertionError("service reached")

    monkeypatch.setattr(service, "search", boom)
    with pytest.raises(ValidationError) as ei:
        contract.search("q", "proc_legal", filters={MARKER: []})
    assert_no_marker(ei.value)


def test_validation_error_has_no_context():
    with pytest.raises(ValidationError) as ei:
        doc(text=MARKER + "\x00")
    assert ei.value.__cause__ is None and ei.value.__context__ is None
    with pytest.raises(ValidationError) as ei:
        _SearchArgs(query="q", collection="c", k=0)
    assert ei.value.__cause__ is None and ei.value.__context__ is None


def test_lone_surrogate_in_source_is_refused():
    with pytest.raises(ValidationError) as ei:
        doc(source=MARKER + "\ud800")
    assert_no_marker(ei.value)


def test_non_utf8_refused_everywhere():
    bad = "x\ud800"
    for field in ("id", "source", "title", "text"):
        with pytest.raises(ValidationError):
            doc(**{field: bad})
    for field in ("citation", "metadata"):
        with pytest.raises(ValidationError):
            doc(**{field: {bad: 1}})
        with pytest.raises(ValidationError):
            doc(**{field: {"a": bad}})
    with pytest.raises(ValidationError):
        _SearchArgs(query=bad, collection="c", k=5)
    with pytest.raises(ValidationError):
        _SearchArgs(query="q", collection="c", k=5, filters={bad: 1})
    with pytest.raises(ValidationError):
        _SearchArgs(query="q", collection="c", k=5, filters={"a": bad})


def test_sanitized_errors_keep_type_and_drop_everything_else():
    cases = []
    with pytest.raises(ValidationError) as ei:
        doc(source=" ")
    cases.append((ei.value, "value_error", "source"))
    with pytest.raises(ValidationError) as ei:
        _SearchArgs(query="q", collection="c", k=0)
    cases.append((ei.value, "greater_than_equal", "k"))
    with pytest.raises(ValidationError) as ei:
        doc(citation={MARKER: []})
    cases.append((ei.value, None, "citation"))
    for exc, etype, field in cases:
        errors = exc.errors()
        assert errors
        for e in errors:
            assert e["loc"] == (field,)
            assert "ctx" not in e and e.get("input", "<hidden>") == "<hidden>"
            assert e["msg"] == "invalid value"
            if etype:
                assert e["type"] == etype
        assert MARKER not in exc.json()


def test_search_argument_bounds():
    ok = dict(collection="c")
    for k in (0, 51):
        with pytest.raises(ValidationError):
            _SearchArgs(query="q", k=k, **ok)
    for k in (1, 50):
        assert _SearchArgs(query="q", k=k, **ok).k == k
    assert _SearchArgs(query="a" * 2000, k=5, **ok)
    with pytest.raises(ValidationError):
        _SearchArgs(query="a" * 2001, k=5, **ok)
    for blank in ("", "   "):
        with pytest.raises(ValidationError):
            _SearchArgs(query=blank, k=5, **ok)


def test_search_delegates_validated_arguments(monkeypatch):
    from modules.retrieval import service

    seen = {}
    monkeypatch.setattr(service, "search", lambda *a: seen.setdefault("args", a) and [])
    contract.search("q", "proc_legal", 3, {"a": 1}, "public")
    assert seen["args"] == ("q", "proc_legal", 3, {"a": 1}, "public")


def test_hit_carries_level_citation_and_model():
    m = ModelRef(model_id="ollama.bge-m3", model_name="bge-m3", dimensions=1024)
    h = Hit(collection="c", document_id="d", chunk_index=0, source="s", title="t", excerpt="e",
            score=0.5, level="internal", citation={"article": "12", "version": 2}, model=m)
    assert h.level == "internal" and h.citation == {"article": "12", "version": 2}
    assert h.model == m
    with pytest.raises(ValidationError):
        Hit(collection="c", document_id="d", chunk_index=0, source="s", title="t", excerpt="e",
            score=0.5, level="bogus", model=m)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_floats_refused(bad):
    cases = [
        lambda: doc(citation={"a": bad}),
        lambda: doc(citation={MARKER: [1, bad]}),
        lambda: doc(citation={MARKER: [[bad]]}),
        lambda: doc(metadata={MARKER: bad}),
        lambda: _SearchArgs(query="a", collection="c", k=5, filters={MARKER: bad}),
    ]
    for build in cases:
        with pytest.raises(ValidationError) as ei:
            build()
        assert_no_marker(ei.value)
    assert doc(citation={"a": 1.5}).citation == {"a": 1.5}
    assert doc(metadata={"a": 1.5}).metadata == {"a": 1.5}
    assert _SearchArgs(query="a", collection="c", k=5, filters={"a": 1.5}).filters == {"a": 1.5}
