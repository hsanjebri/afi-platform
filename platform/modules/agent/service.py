"""agent implementation: the graph is built by a later unit (stub)."""
from kernel.health import ModuleHealth


def run(spec, request):
    raise NotImplementedError("agent.run is planned, not built yet")


def health() -> ModuleHealth:
    return ModuleHealth(module="agent", status="ok", db_schema=None)
