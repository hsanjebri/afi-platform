"""Hands-free voice composition (#91): the Director General's session answered by the real briefing agent.

The voice module knows rooms, speech and the guards; the briefing agent lives in `proc_assistant`. This file, in the
composition root, is the only place that joins them.

- The question is the transcript and nothing else: no topic, no reminder alert, no language. So a spoken request
  cannot prepare a draft or take any action (BF18); it can only ask.
- The reply is spoken only when the code says so: `decide_speakable` runs the guards scan on the exact text and
  checks every figure against the values the system holds. The responder gives the reply the level `internal` only
  then; anything else gets no level, and the voice engine shows the text with a plain notice instead of speaking it.
- The actor is the identity the signed session token carried, set once the Director General is admitted; the roles
  are fixed here because the worker admits nobody else.
"""
from collections.abc import Callable, Sequence

from kernel.telemetry import get_logger
from modules.proc_assistant import contract as assistant
from modules.voice import contract as voice

logger = get_logger("voice")

DIRECTOR_GENERAL = "director_general"
SPEAKABLE_OUTCOMES = frozenset({"answered", "code_answer"})
SPOKEN_LEVEL = "internal"  # the only level the speech models are cleared for

Brief = Callable[..., assistant.BriefingReply]
KnownValues = Callable[[], Sequence[str]]


class AdmittedActor:
    """Who the room admitted; empty until the worker admits the Director General."""

    def __init__(self) -> None:
        self.id: str | None = None

    def admit(self, identity: str) -> None:
        self.id = identity


def briefing_known_values() -> list[str]:
    """The figures the system holds today: the displays of the morning briefing's facts (alerts, critical lots, the
    worst lot). A failure means none are known, so nothing is spoken."""
    try:
        facts = assistant.gather_briefing_facts()
        return [fact.display for fact in assistant.compose_morning_briefing(facts).grounding_facts]
    except Exception as error:
        logger.warning("hands-free known values failed error=%s", type(error).__name__)
        return []


def briefing_responder(actor: AdmittedActor, *, brief: Brief | None = None,
                       known_values: KnownValues = briefing_known_values) -> voice.Responder:
    ask = brief or assistant.brief

    def respond(request: voice.ResponderInput) -> voice.ResponderReply:
        if actor.id is None:
            raise PermissionError("no admitted Director General")
        reply = ask(assistant.BriefingRequest(question=request.text), actor_id=actor.id,
                    actor_roles=(DIRECTOR_GENERAL,))
        speakable = reply.outcome in SPEAKABLE_OUTCOMES and voice.decide_speakable(
            reply.text, known_values=known_values()).speak
        return voice.ResponderReply(text=reply.text, level=SPOKEN_LEVEL if speakable else None)

    return respond


def hands_free_factory() -> voice.HandsFreeBinding:
    """One binding per room: its own actor holder, so two sessions never share an identity."""
    actor = AdmittedActor()
    return voice.HandsFreeBinding(responder=briefing_responder(actor), on_admitted=actor.admit)


def register() -> None:
    voice.register_hands_free(hands_free_factory)
