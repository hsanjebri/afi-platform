"""dalila_sources implementation (skeleton): the reader, the store choice and health."""
from kernel.health import ModuleHealth, stub_health


def run_sources(trigger):
    raise NotImplementedError


def list_sources():
    raise NotImplementedError


def list_runs(limit):
    raise NotImplementedError


def list_documents(state, limit):
    raise NotImplementedError


def get_document(document_id):
    raise NotImplementedError


def health() -> ModuleHealth:
    return stub_health("dalila_sources", "dalila_sources",
                       planned=["source reader", "injection gate", "human clearance of flagged documents"])
