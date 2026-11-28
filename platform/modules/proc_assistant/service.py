"""proc_assistant service: stub for now, the question flow comes next."""
from kernel.health import ModuleHealth, stub_health


def health(db_schema: str) -> ModuleHealth:
    return stub_health("proc_assistant", db_schema, ["ask"])
