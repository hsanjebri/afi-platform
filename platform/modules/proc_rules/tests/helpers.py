"""Test helpers for the rule citation tests: invented legal text in the memory corpus, confirmations, catalogues.

Every text is invented wording ("Phrase inventée pour un test."), never decree text."""
import copy
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from kernel.config import get_settings
from modules.proc_legal import contract as legal
from modules.proc_rules.adapters.yaml_catalogue import Catalogue, citation, fingerprint
from modules.proc_rules.confirmations import RuleConfirmation, store


UNBOUND_TEXT = "reel-test-unbound"  # a valid corpus text id that no test imports: the mapping names nothing real


def real_catalogue() -> Catalogue:
    """A fresh copy of the shipped catalogue, safe to change. Its `citation_texts` is the shipped `to_confirm`."""
    return Catalogue(copy.deepcopy(Catalogue.load(get_settings().rules_path).data))


def bind_text(cat: Catalogue, text_id: str, key: str = "decree") -> None:
    """Set the catalogue's `citation_texts` mapping: the citation text key now names this corpus text id."""
    mapping = cat.data.get("citation_texts")
    if not isinstance(mapping, dict):
        mapping = cat.data["citation_texts"] = {}
    mapping[key] = text_id


def invented_corpus(articles: list[str], *, fictitious: bool = False, label: str = "legal", rank: str = "decree",
                    version: str = "v1", cat: Catalogue | None = None) -> tuple[str, str]:
    """Import an invented text holding the given article keys into the (memory) corpus.

    Returns (text_id, version); the text id is unique per call, so tests never collide. With `cat`, the catalogue's
    `citation_texts.decree` is set to that text id."""
    text_id = f"reel-test-{uuid.uuid4().hex[:8]}"
    source = legal.LegalSource(
        text_id=text_id, title="Texte inventé pour un test", rank=rank, label=label, version=version,
        effective_date="2020-01-01", language="fr", fictitious=fictitious,
        articles=[legal.SourceArticle(key=k, heading=f"Article {k}", text="Phrase inventée pour un test.")
                  for k in articles])
    legal.import_source(source)
    if cat is not None:
        bind_text(cat, text_id)
    return text_id, version


def record(rule_id: str, cat: Catalogue, text_id: str, version: str, by: str = "Agent de test",
           article: str | None = None, bind: bool = True) -> RuleConfirmation:
    """Add a confirmation row carrying the rule's current fingerprint (article defaults to the catalogue's).

    By default the catalogue's `citation_texts.decree` is set to the row's text id (the person set the mapping);
    `bind=False` leaves the mapping alone, for a row on a text the catalogue does not name."""
    if bind:
        bind_text(cat, text_id)
    entry = cat.rule(rule_id)
    return store().add(RuleConfirmation(
        rule_id=rule_id, fingerprint=fingerprint(entry), text_id=text_id,
        article=article or citation(entry)[1] or "1", version=version, confirmed_by=by,
        confirmed_at=datetime.now(UTC)))


def catalogue_with(rule_id: str, **changes: Any) -> Catalogue:
    """The real catalogue with one rule's keys changed (a value of None removes nothing: it sets null) and its
    `citation_texts.decree` set to a valid id that names no imported text."""
    cat = real_catalogue()
    bind_text(cat, UNBOUND_TEXT)  # a mapping a test then binds to its invented text (record, invented_corpus cat=)
    cat.rule(rule_id).update(changes)
    return Catalogue(cat.data)


def write_catalogue(tmp_path: Path, monkeypatch, data: dict) -> Path:
    """Write a catalogue file and point the real loader at it (RASSED_RULES_FILE)."""
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(path))
    get_settings.cache_clear()
    return path


def own_catalogue(rule_id: str = "rule_test", **entry: Any) -> Catalogue:
    """A one-rule catalogue built by the test: a legal deadline citing article 53 unless the keys say otherwise."""
    body: dict[str, Any] = {"id": rule_id, "kind": "legal", "source": "Règle inventée pour un test",
                            "days": 10, "citation": {"text": "decree", "article": "53"}, "status": "active"}
    body.update(entry)
    return Catalogue({"citation_texts": {"decree": UNBOUND_TEXT}, "deadlines": [body]})
