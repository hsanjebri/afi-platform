"""proc_assistant implementation: one `brief` call per request, a reminder draft on an explicit request only.

A question or a topic runs the briefing agent; its reply is delivered only if the grounding check passes on
every fact of the turn, else the answer built by code from the tool facts replaces it whole. `brief` never
raises for a model, guard, tool or validation failure; it raises only the three reminder exceptions.
"""
import logging

from kernel.health import ModuleHealth
from modules.agent import contract as agent
from modules.proc_assistant import briefing, code_answer, grounding, languages, scope, tools
from modules.proc_assistant.contract import (
    BriefingReply, BriefingRequest, DraftRef, ReminderAlertNotFound, ReminderNotAllowed, ReminderRejected,
)
from modules.proc_assistant.labels import lang_of
from modules.proc_drafts import contract as drafts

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
        draft=DraftRef(id=draft.id, kind=draft.kind, status=draft.status, label=draft.label))


def _no_model_reply(reply_language: str, agent_language: str) -> BriefingReply:
    """The route call could not reach a local model: the at-risk answer is built by code, inside a boundary."""
    try:
        output = tools.lots_at_risk(language=agent_language)
        text = code_answer.render(output, agent_language, "no_model")
        outcome = "code_answer"
    except Exception as exc:
        log.warning("direct at-risk call failed: %s", type(exc).__name__)
        text = briefing.TEXTS["tool_failed"][agent_language]
        outcome = "tool_failed"
    return BriefingReply(text=text, outcome=outcome, language=reply_language, route="at_risk",
                         model_written=False)


def _code_reply(reply: agent.AgentReply, reply_language: str, agent_language: str, header_key: str,
                problems: list[str]) -> BriefingReply:
    output = code_answer.output_from_facts(reply.facts)
    if output.summary:
        text = code_answer.render(output, agent_language, header_key)
    else:
        text = reply.text  # no tool fact to rebuild from: the skeleton's own code text
    return BriefingReply(text=text, outcome="code_answer", language=reply_language, route=reply.route,
                         model_written=False, grounding_problems=problems, trace=reply.trace)


def _scope_refusal(request: BriefingRequest) -> BriefingReply | None:
    """Return a fixed ``out_of_scope`` reply when the question is clearly off-topic, else ``None``.

    Language detection runs on the raw question (before Arabizi conversion) so the reply
    language is correct even when the guard fires.  The routing model and every tool are
    bypassed: neither ``agent.run`` nor any tool function is called.
    """
    if scope.classify(request.question) != "off_topic":
        return None
    resolved = languages.resolve(request.question, request.language)
    text = scope.briefing_refusal(resolved.reply_language)
    log.info("briefing out_of_scope: pre-routing guard fired")
    return BriefingReply(text=text, outcome="out_of_scope", language=resolved.reply_language,
                         route=None, model_written=False)


def _question(request: BriefingRequest, resolved: languages.Resolved) -> str:
    if resolved.question.strip():
        return resolved.question
    return briefing.TOPIC_QUESTIONS[request.topic][resolved.agent_language]


def _ask(request: BriefingRequest) -> BriefingReply:
    resolved = languages.resolve(request.question, request.language)
    reply_language, agent_language = resolved.reply_language, resolved.agent_language
    try:
        spec = briefing.build_spec(reply_language, request.topic)
        reply = agent.run(spec, agent.AgentRequest(
            question=_question(request, resolved), language=agent_language, level="confidential",
            context={"language": agent_language}))
        if reply.outcome == "answered":
            problems = grounding.grounding_problems(reply.text, reply.facts)
            if problems:
                result = _code_reply(reply, reply_language, agent_language, "rejected", problems)
            else:
                result = BriefingReply(text=reply.text, outcome="answered", language=reply_language,
                                       route=reply.route, model_written=True, trace=reply.trace)
        elif reply.outcome == "fallback":
            result = _code_reply(reply, reply_language, agent_language, "fallback", [])
        elif reply.outcome == "unavailable" and reply.route is None:
            result = _no_model_reply(reply_language, agent_language)
            result.trace = reply.trace
        else:
            result = BriefingReply(text=reply.text, outcome=reply.outcome, language=reply_language,
                                   route=reply.route, model_written=False, trace=reply.trace)
    except Exception as exc:
        log.warning("briefing failed: %s", type(exc).__name__)
        return BriefingReply(text=briefing.TEXTS["unavailable"][agent_language], outcome="unavailable",
                             language=reply_language, route=None, model_written=False)
    log.info("briefing outcome=%s route=%s problems=%s", result.outcome, result.route,
             ",".join(result.grounding_problems))
    return result


def brief(request: BriefingRequest, *, actor_id: str, actor_roles: frozenset[str]) -> BriefingReply:
    if request.reminder_alert_id is not None:
        return _reminder(request, actor_id, frozenset(actor_roles))
    early = _scope_refusal(request)
    if early is not None:
        return early
    return _ask(request)


def health() -> ModuleHealth:
    return ModuleHealth(module="proc_assistant", status="ok", db_schema=None)
