"""Citations of the catalogue against the texts committed beside it: every active citation must resolve, and its
quote must be a verbatim excerpt of the cited article. The proc_legal fixtures are invented texts; they are copied
into a temporary texts directory and used with `allow_fictitious=True`, never shipped."""
from pathlib import Path

import pytest

from modules.dalila_tools import catalogue
from modules.dalila_tools.catalogue import (
    DEFAULT_TEXTS_DIR,
    load_catalogue,
    load_texts,
    verify_citations,
)
from modules.dalila_tools.models import ConfigError
from modules.dalila_tools.tests.catalogue_helpers import citation, entry, load, sector, texts


def _problems(tmp_path: Path, entries: list[dict], **kwargs):
    return verify_citations(load(tmp_path, entries)[0], texts(tmp_path), **kwargs)


def test_resolving_citation_has_no_problem(tmp_path):
    assert _problems(tmp_path, [entry()], allow_fictitious=True) == []


def test_unknown_text_id(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [entry(citation=citation(text_id="fictif-inconnu"))],
                                        allow_fictitious=True)] == ["text_not_found"]


def test_unknown_version(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [entry(citation=citation(version="v9"))],
                                        allow_fictitious=True)] == ["version_not_found"]


def test_unknown_article(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [entry(citation=citation(article="Art. 99"))],
                                        allow_fictitious=True)] == ["article_not_found"]


def test_article_suffix_normalises(tmp_path):
    """« Art. 3.2 » is the key 3.2 of the guide: the normaliser of proc_legal decides, not a second one."""
    item = entry(kind="qualification", label="recommendation",
                   citation=citation(text="Guide fictif", text_id="fictif-guide-achats", article="Art. 3.2",
                                      quote="le grandovex est un conseil imaginaire"))
    assert _problems(tmp_path, [item], allow_fictitious=True) == []


def test_quote_not_in_article(tmp_path):
    item = entry(citation=citation(quote="le zorbilon est un délai imaginaire"))
    assert [p.reason for p in _problems(tmp_path, [item], allow_fictitious=True)] == ["quote_not_in_article"]


def test_quote_whitespace_and_nfc_normalised(tmp_path):
    """A true quote survives collapsed whitespace and decomposed accents; nothing else is normalised."""
    quote = "phrase  invente\u0301e\n(texte fictif) :\tle zorbilon"
    assert _problems(tmp_path, [entry(citation=citation(quote=quote))], allow_fictitious=True) == []


def test_quote_from_other_article_refused(tmp_path):
    item = entry(citation=citation(article="Art. 2", quote="le zorbilon désigne un objet imaginaire"))
    assert [p.reason for p in _problems(tmp_path, [item], allow_fictitious=True)] == ["quote_not_in_article"]


def test_label_mismatch(tmp_path):
    item = entry(citation=citation(text="Guide fictif", text_id="fictif-guide-achats", article="Art. 1",
                                      quote="le mirlotane est une recommandation imaginaire"))
    assert [p.reason for p in _problems(tmp_path, [item], allow_fictitious=True)] == ["label_mismatch"]


def test_fictitious_source_refused_by_default(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [entry()])] == ["fictitious_source"]


@pytest.mark.parametrize("label", ["internal", "contractual"])
def test_internal_and_contractual_active_entries_refused(tmp_path, label):
    assert [p.reason for p in _problems(tmp_path, [entry(label=label)], allow_fictitious=True)] == [
        "no_repo_format_for_label"]


@pytest.mark.parametrize("cite", [
    citation(text_id=None),
    citation(quote=None),
    citation(quote="  "),
    citation(text_id="Fictif"),
])
def test_active_entry_without_text_id_or_quote_refused_at_load(tmp_path, cite):
    with pytest.raises(ConfigError, match="citation"):
        load(tmp_path, [entry(citation=cite)])


def test_bad_article_key_refused_at_load(tmp_path):
    with pytest.raises(ConfigError, match="canonical article key"):
        load(tmp_path, [entry(citation=citation(article="Art. cinquante"))])


def test_current_fails_closed_on_unresolved_citation(tmp_path, monkeypatch):
    load(tmp_path, [entry(citation=citation(text_id="fictif-inconnu"))])
    monkeypatch.setattr(catalogue, "DEFAULT_PATH", tmp_path / "catalogue.yaml")
    monkeypatch.setattr(catalogue, "DEFAULT_TEXTS_DIR", texts(tmp_path))
    monkeypatch.setattr(catalogue, "_loaded", None)
    with pytest.raises(ConfigError) as err:
        catalogue.current()
    assert "citation does not resolve: e1:text_not_found" in str(err.value)
    assert "zorbilon" not in str(err.value)


def test_to_confirm_unresolved_citation_is_reported_not_refused(tmp_path, monkeypatch):
    cat, _ = load(tmp_path, [entry(id="draft", status="to_confirm", citation=citation(text_id="fictif-inconnu"))])
    texts_dir = texts(tmp_path)
    assert [p.reason for p in verify_citations(cat, texts_dir, allow_fictitious=True)] == ["text_not_found"]
    monkeypatch.setattr(catalogue, "DEFAULT_PATH", tmp_path / "catalogue.yaml")
    monkeypatch.setattr(catalogue, "DEFAULT_TEXTS_DIR", texts_dir)
    monkeypatch.setattr(catalogue, "_loaded", None)
    loaded, ref = catalogue.current()
    assert [e.id for e in loaded.entries] == ["draft"] and ref.status == "to_confirm"


def test_shipped_catalogue_citations_resolve():
    """The 'Done when' gate: every shipped entry resolves against config/texts/, with no fictitious allowance."""
    cat, _ = load_catalogue()
    assert verify_citations(cat) == []


def test_shipped_texts_are_not_fictitious():
    assert all(not source.fictitious for source in load_texts(DEFAULT_TEXTS_DIR))


# ---- the sector vocabulary carries a cited source too ------------------------------------------------------------

def _with_sector(tmp_path: Path, **over):
    return load(tmp_path, [], sectors=["textile"], sector_labels={"textile": sector("textile", **over)})


def test_sector_citation_resolving_accepted(tmp_path):
    cat, _ = _with_sector(tmp_path)
    assert verify_citations(cat, texts(tmp_path), allow_fictitious=True) == []


def test_verify_citations_covers_sector_labels(tmp_path):
    cat, _ = _with_sector(tmp_path, citation=citation(article="Art. 99"))
    problems = verify_citations(cat, texts(tmp_path), allow_fictitious=True)
    assert [(p.entry_id, p.reason) for p in problems] == [("sector:textile", "article_not_found")]


def test_sector_citation_unresolved_refused_at_load(tmp_path, monkeypatch):
    _with_sector(tmp_path, citation=citation(text_id="fictif-inconnu"))
    monkeypatch.setattr(catalogue, "DEFAULT_PATH", tmp_path / "catalogue.yaml")
    monkeypatch.setattr(catalogue, "DEFAULT_TEXTS_DIR", texts(tmp_path))
    monkeypatch.setattr(catalogue, "_loaded", None)
    with pytest.raises(ConfigError) as err:
        catalogue.current()
    assert "citation does not resolve: sector:textile:text_not_found" in str(err.value)
    assert "zorbilon" not in str(err.value)
