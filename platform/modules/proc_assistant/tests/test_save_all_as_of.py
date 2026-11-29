"""The `save_all_options` tool reads the facts at the platform's facts date, not the server's own date (#280)."""
from datetime import date

from kernel import clock
from modules.proc_assistant import tools
from modules.proc_or import contract as or_contract


def test_tool_passes_facts_date(monkeypatch):
    seen = {}

    def fake_save_all(threshold=0.5, settings=None, *, as_of=None):
        seen["as_of"] = as_of
        return []

    monkeypatch.setattr(or_contract, "save_all", fake_save_all)
    monkeypatch.setattr(clock, "facts_date", lambda now=None: date(2031, 3, 4))
    tools.save_all_options(language="fr")
    assert seen["as_of"] == date(2031, 3, 4)
