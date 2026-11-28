"""The regulatory watch never applies anything on its own: running it and accepting every item it found leaves the
legal corpus, the rule catalogue and the drafts exactly as they were. Pages are the invented fixtures; hosts are
reserved `.invalid` names; no socket is opened."""
import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kernel.config import get_settings
from modules.audit import contract as audit
from modules.proc_drafts import contract as drafts
from modules.proc_legal import contract as legal
from modules.proc_legal import service as legal_service
from modules.proc_watch import contract as watch
from modules.proc_watch import service as watch_service
from modules.proc_watch.settings import get_watch_settings

LEGAL_FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "proc_legal" / "tests" / "fixtures"
WATCH_FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "proc_watch" / "tests" / "fixtures"
LISTING = "https://portail.invalid/avis"
NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
ADMIN = watch.Actor(id="u-admin", name="Administrateur juridique", roles=frozenset({"legal_admin"}))


class FakeFetcher:
    def __init__(self, pages: dict[str, bytes]):
        self.pages = pages

    def get(self, target: str) -> bytes:
        return self.pages[target]


def page(name: str) -> bytes:
    return (WATCH_FIXTURES / f"fictif_portail_{name}.html").read_bytes()


@pytest.fixture(autouse=True)
def watch_on(monkeypatch):
    for key, value in {"WATCH_ENABLED": "true", "WATCH_LISTING_URL": LISTING, "WATCH_STORE": "memory"}.items():
        monkeypatch.setenv(key, value)
    get_watch_settings.cache_clear()
    watch_service._reset_memory_store()
    legal_service._reset_memory()
    written: dict[str, audit.AuditEvent] = {}

    def record(event):
        audit.check_event(event)
        written.setdefault(event.dedupe_key, event)
        return event

    monkeypatch.setattr(audit, "record", record)
    yield
    get_watch_settings.cache_clear()
    watch_service._reset_memory_store()
    legal_service._reset_memory()


def load_legal(name: str):
    source, preamble = legal.load_source_file(LEGAL_FIXTURES / name)
    return legal.import_source(source, preamble)


def snapshot() -> dict:
    rules_file = get_settings().rassed.rules_path
    return {
        "texts": [t.model_dump(mode="json") for t in legal.list_texts()],
        "rules_sha256": hashlib.sha256(Path(rules_file).read_bytes()).hexdigest(),
        "drafts": [d.model_dump(mode="json") for d in drafts.list_drafts()],
    }


def run_pages(*names: str) -> watch.RunReport:
    pages = {f"{LISTING}?page={k}": page(name) for k, name in enumerate(names, start=1)}
    # pages the fixtures do not cover come back empty so the listing stops there
    pages.update({f"{LISTING}?page={k}": page("vide") for k in range(len(names) + 1, 21)})
    return watch_service.run_watch(fetcher=FakeFetcher(pages), now=NOW)


def accept_all(decide=watch.decide_item) -> list[watch.WatchItem]:
    items = watch.list_items(limit=200).items
    assert items
    return [decide(item.id, "accepted", ADMIN, now=NOW) for item in items]


def baseline() -> dict:
    assert load_legal("fictif_decret_v1_fr.yaml").status == "imported"
    return snapshot()


def test_run_and_accept_change_no_corpus_rule_or_draft():
    before = baseline()
    assert before["texts"]
    report = run_pages("page1", "page2")
    assert report.items_new > 0
    decided = accept_all()
    assert all(item.status == "accepted" for item in decided)
    assert snapshot() == before


def test_accepting_into_the_corpus_would_be_caught(monkeypatch):
    """The snapshot bites: a decision path that imports a legal source changes it."""
    before = baseline()
    run_pages("page1", "page2")

    def decide_and_import(item_id, decision, actor, **kw):
        item = watch.decide_item(item_id, decision, actor, **kw)
        source, preamble = legal.load_source_file(LEGAL_FIXTURES / "fictif_decret_v2_fr.yaml")
        legal.import_source(source, preamble)
        return item

    accept_all(decide_and_import)
    assert snapshot() != before


def test_run_leaves_every_new_item_pending():
    report = run_pages("page1", "page2")
    items = watch.list_items(limit=200).items
    assert report.items_new == len(items) > 0
    assert {item.status for item in items} == {"pending"}
    assert all(item.decided_by_id is None and item.decided_at is None for item in items)
    assert watch.list_items(status="accepted").items == []
    assert watch.list_items(status="rejected").items == []


def test_hostile_page_changes_no_snapshot_and_stays_pending():
    before = baseline()
    run_pages("hostile")
    assert snapshot() == before
    items = watch.list_items(limit=200).items
    assert items
    assert {item.status for item in items} == {"pending"}
    accept_all()
    assert snapshot() == before
