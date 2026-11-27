"""Pytest plugin: with AFI_TESTS_FORBID_SKIPS=1, a skip without the `afi_data` keyword fails the session.

Covers skipped tests (setup, call, teardown) and skipped collection reports (module-level
`pytest.skip(allow_module_level=True)`, `pytest.importorskip`). Any other value of the variable, or none,
leaves the gate off. A session that already failed keeps its failure code.
"""
import os
from collections.abc import Collection, Iterable

import pytest

ENV = "AFI_TESTS_FORBID_SKIPS"
ALLOWED_KEYWORD = "afi_data"


def skip_reason(longrepr) -> str:
    """The bare reason of a skip report's `longrepr` (a `(path, line, "Skipped: reason")` tuple or a string)."""
    text = longrepr[2] if isinstance(longrepr, tuple) else str(longrepr)
    return text.removeprefix("Skipped: ")


def unexpected_skips(
    records: Iterable[tuple[str, str, Collection[str]]], allowed_keyword: str = ALLOWED_KEYWORD
) -> list[tuple[str, str]]:
    """The `(nodeid, reason)` of every record whose keywords lack `allowed_keyword`."""
    return [(nodeid, reason) for nodeid, reason, keywords in records if allowed_keyword not in keywords]


class SkipGate:
    def __init__(self) -> None:
        self.records: list[tuple[str, str, Collection[str]]] = []

    def pytest_runtest_logreport(self, report) -> None:
        if report.skipped:
            self.records.append((report.nodeid, skip_reason(report.longrepr), set(report.keywords)))

    def pytest_collectreport(self, report) -> None:
        if report.skipped:
            self.records.append((report.nodeid, skip_reason(report.longrepr), set()))

    def pytest_sessionfinish(self, session, exitstatus) -> None:
        if os.environ.get(ENV) != "1":
            return
        found = unexpected_skips(self.records)
        if not found:
            return
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line(f"{ENV}=1: skips without the {ALLOWED_KEYWORD} marker are forbidden", red=True)
            for nodeid, reason in found:
                reporter.write_line(f"{nodeid}: {reason}")
        if exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_configure(config) -> None:
    if not config.pluginmanager.has_plugin("afi-skip-gate"):
        config.pluginmanager.register(SkipGate(), "afi-skip-gate")
