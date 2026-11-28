import pytest
from pydantic import ValidationError

from modules.proc_legal.contract import (
    LegalError, LegalSource, RANK_LABELS, SearchUnavailable, SourceRefused, VersionConflict,
)

RANKS = ["law", "decree", "order", "circular", "guide"]
LABELS = ["legal", "internal", "recommendation"]


def make(**over):
    base = dict(
        text_id="fictif-decret", title="Décret fictif de test (texte fictif)", rank="decree", label="legal",
        version="v1", effective_date="2018-08-01", language="fr", fictitious=True,
        articles=[dict(key="1", heading="Article premier", text="Phrase inventée numéro un (texte fictif).")],
    )
    base.update(over)
    return LegalSource(**base)


@pytest.mark.parametrize("rank", RANKS)
@pytest.mark.parametrize("label", LABELS)
def test_source_rank_label_table(rank, label):
    allowed = {
        "law": {"legal"}, "decree": {"legal"}, "order": {"legal"},
        "circular": {"legal", "recommendation"}, "guide": {"recommendation"},
    }[rank]
    if label in allowed:
        assert make(rank=rank, label=label).label == label
    else:
        with pytest.raises(ValidationError):
            make(rank=rank, label=label)
    assert RANK_LABELS[rank] == allowed


def test_source_refuses_contractual_label():
    with pytest.raises(ValidationError):
        make(label="contractual")


@pytest.mark.parametrize("field,ok,bad", [
    ("text_id", "a" * 64, "a" * 65),
    ("version", "1" * 64, "1" * 65),
])
def test_source_ids_pattern_boundaries(field, ok, bad):
    assert getattr(make(**{field: ok}), field) == ok
    with pytest.raises(ValidationError):
        make(**{field: bad})


@pytest.mark.parametrize("field", ["text_id", "version"])
@pytest.mark.parametrize("bad", ["Upper", "-lead", "", "has space", "a_b"])
def test_source_ids_refuse_bad_shapes(field, bad):
    with pytest.raises(ValidationError):
        make(**{field: bad})


def test_version_allows_dots_text_id_does_not():
    assert make(version="consolidated-2018.1").version == "consolidated-2018.1"
    with pytest.raises(ValidationError):
        make(text_id="a.b")


def test_source_requires_fictitious_and_one_article():
    data = dict(
        text_id="t", title="T (fictif)", rank="decree", label="legal", version="v1",
        effective_date="2018-08-01", language="fr", fictitious=True,
        articles=[dict(key="1", heading="h", text="x")],
    )
    LegalSource(**data)
    no_flag = {k: v for k, v in data.items() if k != "fictitious"}
    with pytest.raises(ValidationError):
        LegalSource(**no_flag)
    with pytest.raises(ValidationError):
        make(articles=[])


@pytest.mark.parametrize("key", ["1", "50", "1234", "50 bis", "5.2", "5.2.1.3", "7 decies"])
def test_source_accepts_canonical_keys(key):
    assert make(articles=[dict(key=key, heading="h", text="t")]).articles[0].key == key


@pytest.mark.parametrize("key", [
    "", "0", "01", "12345", "50bis", "50 BIS", "Article 1", "1er", "premier", "5.", "5.1234", "5.1.2.3.4",
    "50 bis ter", " 1", "1 ", "١",
])
def test_source_refuses_noncanonical_key(key):
    with pytest.raises(ValidationError):
        make(articles=[dict(key=key, heading="h", text="t")])


def test_source_refuses_duplicate_keys():
    with pytest.raises(ValidationError):
        make(articles=[dict(key="1", heading="a", text="x"), dict(key="1", heading="b", text="y")])
    # distinct keys are fine, including a suffix variant of the same number
    ok = make(articles=[dict(key="1", heading="a", text="x"), dict(key="1 bis", heading="b", text="y")])
    assert [a.key for a in ok.articles] == ["1", "1 bis"]


def test_errors_carry_no_text():
    err = SourceRefused("ambiguous_heading", line=12, key="50 bis")
    assert str(err) == "Source refusée : ambiguous_heading, ligne 12, article 50 bis"
    assert str(SourceRefused("no_article")) == "Source refusée : no_article"
    assert (err.reason, err.line, err.key) == ("ambiguous_heading", 12, "50 bis")
    assert str(VersionConflict("content_differs")) == "Conflit de version : content_differs"
    assert str(SearchUnavailable("EmbeddingError")) == "Recherche indisponible : EmbeddingError"
    for e in (err, VersionConflict("x"), SearchUnavailable("X")):
        assert isinstance(e, LegalError)
    assert not isinstance(err, ValueError)


@pytest.mark.parametrize("bad", ["\x00", "\ud800"])
@pytest.mark.parametrize("where", ["title", "source_url", "heading", "text"])
def test_source_refuses_nul_and_lone_surrogate(where, bad):
    secret = f"secret-before{bad}secret-after"
    kwargs = {}
    article = dict(key="7", heading="h", text="t")
    if where in ("title", "source_url"):
        kwargs[where] = secret
    else:
        article[where] = secret
    kwargs["articles"] = [article]
    with pytest.raises(SourceRefused) as info:
        make(**kwargs)
    err = info.value
    assert err.reason == "unsupported_character"
    assert err.key == ("7" if where in ("heading", "text") else None)
    for shown in (str(err), repr(err)):
        assert "secret" not in shown


def test_source_refuses_nul_in_text_id_without_echo():
    with pytest.raises(SourceRefused) as info:
        make(text_id="ab\x00cd")
    assert info.value.reason == "unsupported_character"


def test_validation_errors_do_not_echo_input():
    with pytest.raises(ValidationError) as info:
        make(version="LEAK-ME-UPPER")
    assert "LEAK-ME-UPPER" not in str(info.value)
