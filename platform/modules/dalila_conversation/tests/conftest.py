"""No test of this module reaches a real model: the free-text router's decision port is a refusal unless scripted."""
import pytest

from modules.dalila_conversation import service


def _no_model(request):
    raise RuntimeError("no model in this test")


@pytest.fixture(autouse=True)
def _router_has_no_model(monkeypatch):
    monkeypatch.setattr(service, "_decide_port", lambda: _no_model)
    monkeypatch.setattr(service, "_generate_port", lambda: _no_model)
