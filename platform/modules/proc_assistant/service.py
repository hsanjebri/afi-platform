"""proc_assistant implementation: one `brief` call per request, a reminder draft on an explicit request only.

A question or a topic runs the briefing agent; its reply is delivered only if the grounding check passes on
every fact of the turn, else the answer built by code from the tool facts replaces it whole. `brief` never
raises for a model, guard, tool or validation failure; it raises only the three reminder exceptions.
"""
import logging

from kernel.health import ModuleHealth
from modules.agent import contract as agent
from modules.grounding import contract as grounding
from modules.proc_assistant import briefing, code_answer, execution_figures, languages, tools
from modules.proc_assistant.contract import (
    BriefingReply, BriefingRequest, DraftRef, ReminderAlertNotFound, ReminderNotAllowed, ReminderRejected,
)
from modules.proc_assistant.labels import DRAFT_LABEL, lang_of
from modules.proc_drafts import contract as drafts
from modules.proc_assistant import memory

log = logging.getLogger("proc_assistant")


def _reminder(request: BriefingRequest, actor_id: str, actor_roles: frozenset[str]) -> BriefingReply:
    if not (actor_roles & drafts.EDITOR_ROLES):
        log.info("reminder refused: no editor role")
        raise ReminderNotAllowed("reminder reserved to draft editors")
    language = request.language or "fr"
    try:
        draft = drafts.reminder_from_alert(request.reminder_alert_id, created_by=actor_id)
    except drafts.DraftNotFound as exc:
        log.info("reminder: alert not found")
        raise ReminderAlertNotFound("alert not found") from exc
    except drafts.DraftRejected as exc:
        log.info("reminder: draft rejected")
        raise ReminderRejected("draft rejected") from exc
    except Exception as exc:
        log.warning("reminder failed: %s", type(exc).__name__)
        return BriefingReply(text=briefing.DRAFT_FAILED[lang_of(language)], outcome="unavailable",
                             language=language, route=None, model_written=False)
    log.info("reminder draft prepared")
    return BriefingReply(
        text=code_answer.TEXTS["draft_prepared"][lang_of(language)],
        outcome="draft_prepared", language=language, route=None, model_written=False,
        draft=DraftRef(id=draft.id, kind=draft.kind, status=draft.status,
                       label=DRAFT_LABEL[lang_of(language)]))


def _no_model_reply(reply_language: str, agent_language: str, fmt: str | None = None) -> BriefingReply:
    """The route call could not reach a local model: the at-risk answer is built by code, inside a boundary."""
    try:
        output = tools.lots_at_risk(language=agent_language)
        text = code_answer.render(output, agent_language, "no_model", fmt=fmt)
        outcome = "code_answer"
    except Exception as exc:
        log.warning("direct at-risk call failed: %s", type(exc).__name__)
        text = briefing.TEXTS["tool_failed"][agent_language]
        outcome = "tool_failed"
    return BriefingReply(text=text, outcome=outcome, language=reply_language, route="at_risk",
                         model_written=False, format=fmt)


def _code_reply(reply: agent.AgentReply, reply_language: str, agent_language: str, header_key: str | None,
                problems: list[str], fmt: str | None = None) -> BriefingReply:
    output = code_answer.output_from_facts(reply.facts)
    if output.summary:
        text = code_answer.render(output, agent_language, header_key, fmt=fmt, route=reply.route)
    else:
        text = reply.text  # no tool fact to rebuild from: the skeleton's own code text
    return BriefingReply(text=text, outcome="code_answer", language=reply_language, route=reply.route,
                         model_written=False, format=fmt, grounding_problems=problems, trace=reply.trace)


def _question(request: BriefingRequest, resolved: languages.Resolved) -> str:
    if resolved.question.strip():
        return resolved.question
    return briefing.TOPIC_QUESTIONS[request.topic][resolved.agent_language]


def _ask(request: BriefingRequest, on_reply=None) -> BriefingReply:
    resolved = languages.resolve(request.question, request.language)
    reply_language, agent_language = resolved.reply_language, resolved.agent_language
    fmt = request.format  # format preference carried from memory.converse via request.format
    try:
        spec = briefing.build_spec(reply_language, request.topic)
        reply = agent.run(spec, agent.AgentRequest(
            question=_question(request, resolved), language=agent_language, level="confidential",
            context={"language": agent_language, **execution_figures.read(resolved.question).context()}))
        if on_reply is not None:
            on_reply(reply)
        if reply.outcome == "answered":
            problems = grounding.grounding_problems(reply.text, reply.facts)
            if problems:
                result = _code_reply(reply, reply_language, agent_language, "rejected", problems, fmt=fmt)
            elif fmt is not None:
                # A format was requested: rebuild from tool facts so the shape is guaranteed (#156).
                # model_written stays True because the words around the tokens come from the model;
                # only the structure (short/table/detailed) is imposed by code.
                result = _code_reply(reply, reply_language, agent_language, None, [], fmt=fmt)
                result = result.model_copy(update={"outcome": "answered", "model_written": True})
            else:
                result = BriefingReply(text=reply.text, outcome="answered", language=reply_language,
                                       route=reply.route, model_written=True, format=fmt, trace=reply.trace)
        elif reply.outcome == "fallback":
            result = _code_reply(reply, reply_language, agent_language, "fallback", [], fmt=fmt)
        elif reply.outcome == "unavailable" and reply.route is None:
            result = _no_model_reply(reply_language, agent_language, fmt=fmt)
            result.trace = reply.trace
        else:
            result = BriefingReply(text=reply.text, outcome=reply.outcome, language=reply_language,
                                   route=reply.route, model_written=False, format=fmt, trace=reply.trace)
    except Exception as exc:
        log.warning("briefing failed: %s", type(exc).__name__)
        return BriefingReply(text=briefing.TEXTS["unavailable"][agent_language], outcome="unavailable",
                             language=reply_language, route=None, model_written=False)
    log.info("briefing outcome=%s route=%s format=%s problems=%s", result.outcome, result.route, fmt,
             ",".join(result.grounding_problems))
    return result


def brief(request: BriefingRequest, *, actor_id: str, actor_roles: frozenset[str]) -> BriefingReply:
    if request.reminder_alert_id is not None:
        return _reminder(request, actor_id, frozenset(actor_roles))
    return memory.converse(request, actor_id, _ask)


def health() -> ModuleHealth:
    return ModuleHealth(module="proc_assistant", status="ok", db_schema=None)
