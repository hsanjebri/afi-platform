"""dalila_assistant widget port: the widget's `ConversationPort` answered by the assistant.

The widget has no device of its own: the device id is derived from the conversation id the script keeps in memory,
so a conversation id is the only thing that resumes a conversation. A new conversation (none sent, or one the
memory no longer knows) gets its id here, and the page context (zone, lot) seeds its focus once, before the first
turn. The widget has no button path: the guided shortcuts come back as follow-ups whose question is their label,
and a lot is always named by AFI's lot number, never by the database id (a lot without a number that may be shown
gets no follow-up).
"""
import hashlib
import logging
import secrets

from modules.dalila_assistant import memory, place_names
from modules.dalila_assistant.models import (
    MAX_TEXT_CHARS, AssistantReply, AssistantRequest, Block, SpokenAskRequest)
from modules.dalila_assistant.routes import place_fields
from modules.dalila_assistant.routes.base import AssistantState
from modules.dalila_conversation.contract import ChoiceOption, Lang
from modules.dalila_tools import contract as tools
from modules.dalila_widget.contract import (
    ConversationAnswer, ConversationRequest, FollowUp, PageContext, SpokenConversationAnswer,
    SpokenConversationRequest, WidgetCitation)

logger = logging.getLogger(__name__)

ANSWERER = "dalila_assistant-v1"
DEVICE_PREFIX = "widget_"
LOT_CHOICE_PREFIX = "lot:"


def device_id(conversation_id: str) -> str:
    """`widget_` + the first 24 hex characters of sha256(conversation id)."""
    return DEVICE_PREFIX + hashlib.sha256(conversation_id.encode()).hexdigest()[:24]


def context_zone(context: PageContext) -> int | None:
    """The page's zone as a code the assistant knows: an int code through `zone_by_code`, a name through
    `place_names.find` (a zone, or a governorate with exactly one zone). Unknown, ambiguous or unreadable: None, so
    the page context never makes a turn fail or wait."""
    try:
        if context.zone_code is not None:
            zone = place_names.zone_by_code(context.zone_code)
            return zone.code if zone is not None else None
        if context.zone_name is not None:
            place = place_names.find(context.zone_name)
            if place is not None and (place.kind == "zone" or len(place.zones) == 1):
                return place.zones[0].code
    except Exception as exc:  # noqa: BLE001 - a lookup failure drops the focus, never the turn
        logger.info("dalila assistant widget context zone unavailable: %s", type(exc).__name__)
    return None


def _seeded_state(context: PageContext) -> AssistantState:
    lot_ids = (context.lot_id,) if context.lot_id is not None else ()
    return AssistantState(focus_zone_code=context_zone(context), focus_lot_ids=lot_ids, language=context.language)


def start(conversation_id: str | None, context: PageContext) -> tuple[str, str]:
    """(device id, conversation id) of this turn. A known conversation is resumed unchanged; otherwise a new id is
    made and its state, seeded from the page context, is saved so the turn finds it."""
    if conversation_id is not None:
        _, resumed = memory.begin(device_id(conversation_id), conversation_id)
        if resumed == conversation_id:
            return device_id(conversation_id), conversation_id
    fresh = secrets.token_hex(16)
    device = device_id(fresh)
    memory.save(device, fresh, _seeded_state(context))
    return device, fresh


def _block_lines(block: Block) -> list[str]:
    if block.type == "paragraph":
        return [block.text]
    if block.type == "item":
        return [f"- {block.text}"]
    return [" | ".join(block.columns), *(" | ".join(row) for row in block.rows)]


def answer_text(reply: AssistantReply) -> str:
    """The reply text, then every block flattened to lines (tables as `a | b` rows)."""
    lines = [reply.text.strip()] if reply.text.strip() else []
    for block in reply.blocks:
        lines.extend(line for line in _block_lines(block) if line.strip())
    return "\n".join(lines)


def _lot_label(lot_id: int, lang: Lang) -> str | None:
    """« Lot 05 — Zone » from the allowlisted lot sheet; None when no number may be shown."""
    try:
        sheet = tools.lot_sheet(lot_id=lot_id)
    except Exception as exc:  # the type only: a lookup failure drops the follow-up, never shows the id
        logger.info("dalila assistant widget lot label unavailable: %s", type(exc).__name__)
        return None
    lot = place_fields.place_lot(sheet)
    if lot.number_masked or lot.lot_number is None:
        return None
    title = place_fields.LABELS["lot_number_of"][lang].format(number=lot.lot_number)
    return f"{title} — {place_fields.zone_display(place_fields.place_zone(sheet.zone), lang)}"


def _choice_label(choice: ChoiceOption, lang: Lang) -> str | None:
    if choice.key.startswith(LOT_CHOICE_PREFIX):
        return _lot_label(choice.value, lang) if choice.value is not None else None
    label = choice.labels.get(lang) or choice.labels.get("fr")
    return label.strip() if label and label.strip() else None


def follow_ups(reply: AssistantReply) -> list[FollowUp]:
    """The guided shortcuts as follow-ups: label in the reply language, question = the label."""
    result: list[FollowUp] = []
    for choice in reply.choices:
        label = _choice_label(choice, reply.language)
        if label is not None and all(item.label != label for item in result):
            question = label
            if choice.key.startswith(place_names.ZONE_CHOICE_PREFIX):   # a zone name alone is no question
                question = place_names.zone_question(label, reply.language)
            result.append(FollowUp(label=label, question=question))
    return result


def to_answer(reply: AssistantReply, context: PageContext) -> ConversationAnswer:
    language = reply.language if reply.language in ("fr", "ar", "en") else context.language
    return ConversationAnswer(
        text=answer_text(reply),
        language=language,
        sources=[],
        follow_ups=follow_ups(reply),
        provisional=not reply.model_written and reply.outcome == "unavailable",
        answerer=ANSWERER,
        conversation_id=reply.conversation_id,
        citations=[WidgetCitation(title=c.title, url=c.url, excerpt=c.excerpt, label=c.label)
                   for c in reply.citations],
    )


def _cut(text: str) -> str:
    """The widget accepts longer questions than the assistant: keep the first 500 characters."""
    return text.strip()[:MAX_TEXT_CHARS].strip()


class AssistantWidgetPort:
    """`ConversationPort` and `SpokenConversationPort` of dalila_widget, answered by the assistant."""

    def answer(self, request: ConversationRequest) -> ConversationAnswer:
        from modules.dalila_assistant import contract
        device, conversation_id = start(request.conversation_id, request.context)
        reply = contract.ask(AssistantRequest(
            device_id=device, conversation_id=conversation_id, text=_cut(request.question),
            language=request.context.language, channel="widget"))
        return to_answer(reply, request.context)

    def answer_spoken(self, request: SpokenConversationRequest) -> SpokenConversationAnswer:
        from modules.dalila_assistant import contract
        device, conversation_id = start(request.conversation_id, request.context)
        spoken = contract.ask_spoken(SpokenAskRequest(
            device_id=device, conversation_id=conversation_id, transcript=_cut(request.transcript),
            language=request.context.language, channel="widget"), consent_version=request.consent_version)
        return SpokenConversationAnswer(answer=to_answer(spoken.reply, request.context),
                                        audio_b64=spoken.audio_b64, audio_mime=spoken.audio_mime)
