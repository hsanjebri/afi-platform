"""Coded events for the insights engine: one per turn, one per search, one more when the search left the visitor short.

A payload holds closed codes, ids of the catalogue and counts, nothing else: never the typed text, the raw surface
(only its band), the device id or the conversation id (only a keyed reference to it). Publishing never raises and
never changes a reply: a failure is logged by exception class and the turn goes on.
"""
import logging

from kernel.events import Event, bus
from modules.dalila_conversation.contract import (
    SEARCH_OUTCOMES, SECTOR_NOT_ASKED, TURN_ANALYSED, UNMET_OUTCOMES, Channel, ConverseReply, DialogueState,
    TurnAnalysis, area_band,
)
from modules.identity import contract as identity
from modules.identity.contract import SessionRef, SessionRefKeyMissing

log = logging.getLogger("dalila_conversation")

SOURCE = "dalila_conversation"
TURN_COMPLETED = "dalila_conversation.turn_completed"
SEARCH_COMPLETED = "dalila_conversation.search_completed"
SEARCH_UNMET = "dalila_conversation.search_unmet"


def _session_keys(conversation_id: str) -> dict:
    """The keyed reference of the conversation; without a usable key the event is still sent, and gets held back."""
    try:
        ref = identity.visitor_session_ref(conversation_id)
    except SessionRefKeyMissing:
        log.warning("insight event published without a session reference: the key is missing")
        return {"session_ref": None, "session_key_fp": None, "actor_kind": "user"}
    return {"session_ref": ref.ref, "session_key_fp": ref.key_fp, "actor_kind": "user"}


def is_search(before: DialogueState, reply: ConverseReply) -> bool:
    """A search is the turn that enters the ranked step; choosing a lot at that step is not a new search."""
    return before.step != "ranked" and reply.step == "ranked" and reply.outcome in SEARCH_OUTCOMES


def build_events(before: DialogueState, after: DialogueState, reply: ConverseReply,
                 channel: Channel = "unknown") -> list[Event]:
    """The sector of a search is a catalogue code, `other` or `not_asked`, never text: every search carries one."""
    keys = _session_keys(reply.conversation_id)
    events = [Event(TURN_COMPLETED, {
        "step": reply.step, "outcome": reply.outcome, "language": after.language,
        "channel": channel,
    } | keys, SOURCE)]
    if is_search(before, reply):
        search = {
            "governorate_id": after.governorate_id, "zone_code": after.zone_code,
            "sector": after.sector_code or SECTOR_NOT_ASKED,
            "area_band": area_band(after.requested_area), "outcome": reply.outcome, "candidates": reply.candidates,
        } | keys
        events.append(Event(SEARCH_COMPLETED, search, SOURCE))
        if reply.outcome in UNMET_OUTCOMES:
            events.append(Event(SEARCH_UNMET, dict(search), SOURCE))
    return events


def publish_turn(before: DialogueState, after: DialogueState, reply: ConverseReply,
                 channel: Channel = "unknown") -> None:
    """Publish the events of a finished turn; every failure is swallowed so the visitor never sees it."""
    try:
        for event in build_events(before, after, reply, channel):
            bus.publish(event)
    except Exception as exc:
        log.warning("insight events not published: %s", type(exc).__name__)


def analysis_ref(conversation_id: str) -> SessionRef | None:
    """The keyed reference of the conversation for an analysed turn; None without a usable key or a valid id."""
    try:
        return identity.visitor_session_ref(conversation_id)
    except (SessionRefKeyMissing, ValueError):
        return None


def publish_analysis(analysis: TurnAnalysis, ref: SessionRef) -> None:
    """Publish the four codes of an analysed turn under the keyed session reference; never raises.

    The payload holds the four codes and the session keys, nothing else: no text, no conversation id."""
    try:
        payload = analysis.model_dump() | {"session_ref": ref.ref, "session_key_fp": ref.key_fp,
                                            "actor_kind": "user"}
        bus.publish(Event(TURN_ANALYSED, payload, SOURCE))
    except Exception as exc:
        log.warning("analysis event not published: %s", type(exc).__name__)
