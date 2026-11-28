"""Test doubles for dalila_sources: indexer, redactor, fetcher, gate spy, failing store, source file writer.

All data is invented. The doubles never touch the network.
"""
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from modules.dalila_sources import gate
from modules.dalila_sources.adapters.fetch import Fetched, FetchFailed
from modules.dalila_sources.contract import SourceSpec
from modules.dalila_sources.indexing import RedactionFailed, RedactionUnsafe


class FakeIndexer:
    """Records calls; fails the first N calls on request; and FAILS THE TEST (`pytest.fail`, which `except Exception`
    does not catch) when it is called against the rules: `index` with an inactive source, a current document that is
    not ready, or a `fetched_url` different from the source URL; `index` or `withdraw` without the run lock."""

    def __init__(self, store, *, fail_index: int = 0, fail_withdraw: int = 0,
                 index_error: Exception | None = None, withdraw_error: Exception | None = None) -> None:
        self.store = store
        self.fail_index = fail_index
        self.fail_withdraw = fail_withdraw
        self.index_error = index_error or RuntimeError("index down")
        self.withdraw_error = withdraw_error or RuntimeError("delete down")
        self.calls: list[tuple[str, str]] = []  # ("index" | "withdraw", source id)
        self.documents: list[Any] = []  # every document handed to index, in order
        self.seen: list[Any] = []  # IndexState read during each call, in order

    def _check_lock(self, what: str) -> None:
        if not self.store.lock_held():
            pytest.fail(f"{what} called without the run lock")

    def index(self, document) -> None:
        self._check_lock("index")
        self.calls.append(("index", document.id))
        self.seen.append(self.store.get_index_state(document.id))
        source = self.store.get_source(document.id)
        if source is None or not source.active:
            pytest.fail("index called for an inactive or unknown source")
        if source.current_document_id is None:
            pytest.fail("index called for a source with no current document")
        current = self.store.get_document(source.current_document_id)
        if current.state != "ready":
            pytest.fail("index called for a document that is not ready")
        if current.fetched_url != source.url:
            pytest.fail("index called for a document fetched from another url")
        if self.fail_index > 0:
            self.fail_index -= 1
            raise self.index_error
        self.documents.append(document)

    def withdraw(self, source_id: str) -> None:
        self._check_lock("withdraw")
        self.calls.append(("withdraw", source_id))
        self.seen.append(self.store.get_index_state(source_id))
        if self.fail_withdraw > 0:
            self.fail_withdraw -= 1
            raise self.withdraw_error

    @property
    def index_calls(self) -> int:
        return sum(1 for kind, _ in self.calls if kind == "index")

    @property
    def withdraw_calls(self) -> int:
        return sum(1 for kind, _ in self.calls if kind == "withdraw")


class FakeRedactor:
    """`mode`: "identity" returns the text, "unsafe" raises RedactionUnsafe, "failed" raises RedactionFailed."""

    def __init__(self, mode: str = "identity", transform: Callable[[str], str] | None = None) -> None:
        self.mode = mode
        self.transform = transform
        self.calls: list[str] = []

    def redact(self, text: str) -> str:
        self.calls.append(text)
        if self.mode == "unsafe":
            raise RedactionUnsafe("boundary_finding")
        if self.mode == "failed":
            raise RedactionFailed("GuardsUnavailable")
        return self.transform(text) if self.transform else text


class FakeFetcher:
    """Maps a URL to a `Fetched`, a `FetchFailed` or a list of them (one per call, the last one repeats)."""

    def __init__(self, responses: dict[str, Fetched | FetchFailed | Sequence[Fetched | FetchFailed]]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def fetch(self, url: str, *, kind: str | None = None, max_body_bytes: int | None = None) -> Fetched:
        self.calls.append(url)
        response = self.responses[url]
        if isinstance(response, (list, tuple)):
            response = response[min(self.calls.count(url) - 1, len(response) - 1)]
        if isinstance(response, FetchFailed):
            raise response
        return response


def spy_gate(monkeypatch, *, extra_codes: Sequence[str] = (), modules: Sequence[Any] = ()) -> SimpleNamespace:
    """Replace `inspect` on the gate module (and on any module in `modules` that imported it by name) with a spy that
    calls the real gate, records `(visible, source)` and adds a finding for each code in `extra_codes`."""
    real = gate.inspect
    spy = SimpleNamespace(calls=[], extra_codes=list(extra_codes))

    def inspect(visible: str, source: str = ""):
        spy.calls.append((visible, source))
        verdict = real(visible, source)
        if not spy.extra_codes:
            return verdict
        extra = tuple(gate.Finding(code=c, part="visible", count=1) for c in spy.extra_codes)
        return gate.Verdict(flagged=True, findings=verdict.findings + extra)

    monkeypatch.setattr(gate, "inspect", inspect)
    for module in modules:
        monkeypatch.setattr(module, "inspect", inspect)
    return spy


class FailingStore:
    """Wraps a store and raises `error` from the named method (the first `times` calls, or always when None)."""

    def __init__(self, inner, method: str, error: Exception | None = None, times: int | None = None) -> None:
        self._inner = inner
        self._method = method
        self._error = error or RuntimeError("store down")
        self._times = times
        self.failures = 0

    def __getattr__(self, name: str):
        attr = getattr(self._inner, name)
        if name != self._method or not callable(attr):
            return attr

        def failing(*args, **kwargs):
            if self._times is None or self.failures < self._times:
                self.failures += 1
                raise self._error
            return attr(*args, **kwargs)
        return failing


def sources_file(tmp_path: Path, specs: Sequence[SourceSpec], name: str = "sources.yaml") -> Path:
    """Write a sources configuration file with the given entries and return its path."""
    entries = [{"id": s.id, "url": s.url, "kind": s.kind, "title": s.title, "level": s.level} for s in specs]
    path = tmp_path / name
    path.write_text(yaml.safe_dump({"version": 1, "sources": entries}, allow_unicode=True), encoding="utf-8")
    return path
