"""Shared fixtures of the free-text tests (#297): a world with Kasserine and a « Zone A », and a one-call `ask`."""
from modules.dalila_conversation import memory, service
from modules.dalila_conversation.contract import ConverseReply, ConverseRequest, DialogueState
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, FakeReads, lot, using, world, zone

CONVERSATION = "f" * 32


def free_world() -> FakeReads:
    """The base world plus governorate 11 (Kasserine): zone 5 « Zone A » with three lots, zone 6 with one."""
    base = world()
    zones = [*base.zones, zone(5, 11, name_fr="Zone A"), zone(6, 11, name_fr="Zone B")]
    lots = [*base.lots,
            lot(5001, 5, lot_number="A", area=4999), lot(5002, 5, lot_number="B", area=5000),
            lot(5003, 5, lot_number="C", area=5001), lot(6001, 6, lot_number="A", area=9000)]
    return FakeReads(lots, zones)


def ask(text: str | None = None, *, choice: str | None = None, state: DialogueState | None = None,
        language: str | None = None, fake: FakeReads | None = None) -> tuple[ConverseReply, DialogueState]:
    """One turn from `state` (default: the first step) on the free world; returns the reply and the stored state."""
    memory.reset()
    memory.save(DEVICE, CONVERSATION, state or DialogueState())
    with using(fake or free_world()):
        reply = service.converse(ConverseRequest(device_id=DEVICE, conversation_id=CONVERSATION, text=text,
                                                 choice=choice, language=language))
    return reply, memory.begin(DEVICE, CONVERSATION)[0]


STEPS = {
    "governorate": DialogueState(step="governorate"),
    "zone": DialogueState(step="zone", governorate_id=11),
    "area": DialogueState(step="area", governorate_id=11, zone_code=5),
    "ranked": DialogueState(step="ranked", governorate_id=11, zone_code=5, requested_area=5000,
                            shown_lot_ids=(5002, 5001, 5003)),
    "done": DialogueState(step="done", governorate_id=11, zone_code=5, requested_area=5000,
                          shown_lot_ids=(5002, 5001, 5003), chosen_lot_ids=(5002,)),
}


def scripted_router(monkeypatch, choice: str, probability: float = 0.9) -> list:
    """Make the router's closed decision answer `choice`; returns the requests it received."""
    from modules.inference.contract import CallUsage, Decision

    seen: list = []

    def decide(request):
        seen.append(request)
        other = next(option for option in request.options if option != choice)
        return Decision(task=request.task, choice=choice, probabilities={choice: probability,
                                                                         other: round(1 - probability, 6)},
                        usage=CallUsage(provider="fake", model="fake", latency_ms=1, trace_id="t"))

    monkeypatch.setattr(service, "_decide_port", lambda: decide)
    return seen


def activity_answer(answer: str = "allowed", *, zone_code: int = 5, query: str = "textile", confirmation_id: int | None = 7,
                    stale_because: str | None = None, quote: str = "Les activités textiles sont admises.", page: int = 3,
                    conditions: list[str] | None = None, candidates: list[str] | None = None, cite: bool = True):
    """An `ActivityAnswer` as `dalila_activities.check_activity` returns it."""
    from modules.dalila_activities import contract as activities

    citations = [activities.Citation(zone_document_id=1, document_id=2, file_name="cahier_zone_a.pdf", sha256="ab" * 32,
                                     page=page, quote=quote)] if cite else []
    return activities.ActivityAnswer(zone_code=zone_code, query=query, activity_id="textile" if answer != "unknown" else None,
                                     answer=answer, stale_because=stale_because, conditions=conditions or [],
                                     citations=citations, candidates=candidates or [], confirmation_id=confirmation_id)


def passage(*, title: str = "Guide de l'investisseur", excerpt: str = "Le dossier comprend la demande et le plan.",
            citation: dict | None = None, level: str = "public", document_id: str = "knowledge/1"):
    from modules.dalila_semantic import contract as semantic

    return semantic.KnowledgePassage(collection="dalila_knowledge", document_id=document_id, source="afi.example",
                                     title=title, excerpt=excerpt, level=level,
                                     citation=citation if citation is not None else {"page": 4, "version": "2026-01", "kind": "internal"})
