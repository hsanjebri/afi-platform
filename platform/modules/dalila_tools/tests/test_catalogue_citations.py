"""Citations of the catalogue against the texts committed beside it: every active citation must resolve, and its
quote must be a verbatim excerpt of the cited article. The proc_legal fixtures are invented texts; they are copied
into a temporary texts directory and used with `allow_fictitious=True`, never shipped."""
import shutil
from pathlib import Path

import pytest
import yaml

from modules.dalila_tools import catalogue
from modules.dalila_tools.catalogue import (
    DEFAULT_TEXTS_DIR, load_catalogue, load_texts, verify_citations,
)
from modules.dalila_tools.models import ConfigError

FIXTURES = Path(__file__).parents[2] / "proc_legal" / "tests" / "fixtures"
TEXTS = ("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml", "fictif_guide_fr.yaml")


def _texts(tmp_path: Path) -> Path:
    texts = tmp_path / "texts"
    texts.mkdir(exist_ok=True)
    for name in TEXTS:
        shutil.copy(FIXTURES / name, texts / name)
    return texts


def _citation(**over) -> dict:
    cite = {"text": "Décret fictif de test", "text_id": "fictif-decret-achats", "article": "Art. 1",
            "version": "v1", "quote": "le zorbilon désigne un objet imaginaire"}
    cite.update(over)
    return cite


def _entry(**over) -> dict:
    entry = {"id": "e1", "kind": "incentive", "label": "legal", "status": "active", "citation": _citation(),
             "title_fr": "Avantage fictif", "title_ar": "امتياز وهمي",
             "conditions": [{"field": "project.direct_jobs", "op": "gte", "value": 1}]}
    entry.update(over)
    return entry


def _load(tmp_path: Path, entries: list[dict]):
    path = tmp_path / "catalogue.yaml"
    path.write_text(yaml.safe_dump({"status": "to_confirm", "entries": entries}, allow_unicode=True), encoding="utf-8")
    return load_catalogue(path)[0]


def _problems(tmp_path: Path, entries: list[dict], **kwargs):
    return verify_citations(_load(tmp_path, entries), _texts(tmp_path), **kwargs)


def test_resolving_citation_has_no_problem(tmp_path):
    assert _problems(tmp_path, [_entry()], allow_fictitious=True) == []


def test_unknown_text_id(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [_entry(citation=_citation(text_id="fictif-inconnu"))],
                                        allow_fictitious=True)] == ["text_not_found"]


def test_unknown_version(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [_entry(citation=_citation(version="v9"))],
                                        allow_fictitious=True)] == ["version_not_found"]


def test_unknown_article(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [_entry(citation=_citation(article="Art. 99"))],
                                        allow_fictitious=True)] == ["article_not_found"]


def test_article_suffix_normalises(tmp_path):
    """« Art. 3.2 » is the key 3.2 of the guide: the normaliser of proc_legal decides, not a second one."""
    entry = _entry(kind="qualification", label="recommendation",
                   citation=_citation(text="Guide fictif", text_id="fictif-guide-achats", article="Art. 3.2",
                                      quote="le grandovex est un conseil imaginaire"))
    assert _problems(tmp_path, [entry], allow_fictitious=True) == []


def test_quote_not_in_article(tmp_path):
    entry = _entry(citation=_citation(quote="le zorbilon est un délai imaginaire"))
    assert [p.reason for p in _problems(tmp_path, [entry], allow_fictitious=True)] == ["quote_not_in_article"]


def test_quote_whitespace_and_nfc_normalised(tmp_path):
    """A true quote survives collapsed whitespace and decomposed accents; nothing else is normalised."""
    quote = "phrase  invente\u0301e\n(texte fictif) :\tle zorbilon"
    assert _problems(tmp_path, [_entry(citation=_citation(quote=quote))], allow_fictitious=True) == []


def test_quote_from_other_article_refused(tmp_path):
    entry = _entry(citation=_citation(article="Art. 2", quote="le zorbilon désigne un objet imaginaire"))
    assert [p.reason for p in _problems(tmp_path, [entry], allow_fictitious=True)] == ["quote_not_in_article"]


def test_label_mismatch(tmp_path):
    entry = _entry(citation=_citation(text="Guide fictif", text_id="fictif-guide-achats", article="Art. 1",
                                      quote="le mirlotane est une recommandation imaginaire"))
    assert [p.reason for p in _problems(tmp_path, [entry], allow_fictitious=True)] == ["label_mismatch"]


def test_fictitious_source_refused_by_default(tmp_path):
    assert [p.reason for p in _problems(tmp_path, [_entry()])] == ["fictitious_source"]


@pytest.mark.parametrize("label", ["internal", "contractual"])
def test_internal_and_contractual_active_entries_refused(tmp_path, label):
    assert [p.reason for p in _problems(tmp_path, [_entry(label=label)], allow_fictitious=True)] == [
        "no_repo_format_for_label"]


@pytest.mark.parametrize("cite", [
    _citation(text_id=None),
    _citation(quote=None),
    _citation(quote="  "),
    _citation(text_id="Fictif"),
])
def test_active_entry_without_text_id_or_quote_refused_at_load(tmp_path, cite):
    with pytest.raises(ConfigError, match="citation"):
        _load(tmp_path, [_entry(citation=cite)])


def test_bad_article_key_refused_at_load(tmp_path):
    with pytest.raises(ConfigError, match="canonical article key"):
        _load(tmp_path, [_entry(citation=_citation(article="Art. cinquante"))])


def test_current_fails_closed_on_unresolved_citation(tmp_path, monkeypatch):
    _load(tmp_path, [_entry(citation=_citation(text_id="fictif-inconnu"))])
    monkeypatch.setattr(catalogue, "DEFAULT_PATH", tmp_path / "catalogue.yaml")
    monkeypatch.setattr(catalogue, "DEFAULT_TEXTS_DIR", _texts(tmp_path))
    monkeypatch.setattr(catalogue, "_loaded", None)
    with pytest.raises(ConfigError) as err:
        catalogue.current()
    assert "citation does not resolve: e1:text_not_found" in str(err.value)
    assert "zorbilon" not in str(err.value)


def test_to_confirm_unresolved_citation_is_reported_not_refused(tmp_path, monkeypatch):
    entry = _entry(id="draft", status="to_confirm", citation=_citation(text_id="fictif-inconnu"))
    cat = _load(tmp_path, [entry])
    texts = _texts(tmp_path)
    assert [p.reason for p in verify_citations(cat, texts, allow_fictitious=True)] == ["text_not_found"]
    monkeypatch.setattr(catalogue, "DEFAULT_PATH", tmp_path / "catalogue.yaml")
    monkeypatch.setattr(catalogue, "DEFAULT_TEXTS_DIR", texts)
    monkeypatch.setattr(catalogue, "_loaded", None)
    loaded, ref = catalogue.current()
    assert [e.id for e in loaded.entries] == ["draft"] and ref.status == "to_confirm"


def test_shipped_catalogue_citations_resolve():
    """The 'Done when' gate: every shipped entry resolves against config/texts/, with no fictitious allowance."""
    cat, _ = load_catalogue()
    assert verify_citations(cat) == []


def test_shipped_texts_are_not_fictitious():
    assert all(not source.fictitious for source in load_texts(DEFAULT_TEXTS_DIR))
