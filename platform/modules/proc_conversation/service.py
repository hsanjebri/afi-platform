"""proc_conversation service: health and the holder of the in-memory store used by tests."""
from kernel.health import ModuleHealth

_memory_store = None


def health(db_schema: str) -> ModuleHealth:
    return ModuleHealth(module="proc_conversation", status="ok", db_schema=db_schema,
                        details={"functions": ["read_cues", "mentions", "is_amount", "resolve", "begin", "save",
                                               "forget"]})


def _reset_memory_store() -> None:
    """Tests only: the next use starts from an empty in-memory store."""
    global _memory_store
    _memory_store = None
