"""proc_assistant implementation: `brief` is filled in by the units that follow; `health` is always ok."""
from kernel.health import ModuleHealth
from modules.proc_assistant.contract import BriefingReply, BriefingRequest


def brief(request: BriefingRequest, *, actor_id: str, actor_roles: frozenset[str]) -> BriefingReply:
    raise NotImplementedError("brief is implemented by the service unit")


def health() -> ModuleHealth:
    return ModuleHealth(module="proc_assistant", status="ok", db_schema=None)
