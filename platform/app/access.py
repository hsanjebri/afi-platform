"""One declarative permission table and the global guard that enforces it on every route of the API."""
from typing import Final

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

from modules.identity.adapters.http import session_user
from modules.identity.contract import Role, has_any_role

# sentinels: a route is public, open to any signed-in user, or refused to everyone
PUBLIC: Final = "public"
ANY_SESSION: Final = "any_session"
DENY: Final = "deny"

Rule = str | frozenset[Role]

READ_TENDERS: frozenset[Role] = frozenset({
    "procurement_officer", "committee_secretariat", "evaluation_member", "technical", "finance", "director_general",
})
PLANNING: frozenset[Role] = frozenset({"procurement_officer", "committee_secretariat", "director_general"})
# the trust gate (#50): who may word a draft, and who may validate or discard it (kept equal to proc_drafts by a test)
DRAFT_EDITORS: frozenset[Role] = frozenset({"procurement_officer", "committee_secretariat", "director_general"})
DRAFT_VALIDATORS: frozenset[Role] = frozenset({"procurement_officer", "director_general"})
# who records an actual delivery date (#58), kept equal to proc_execution by a test
DELIVERY_RECORDERS: frozenset[Role] = frozenset({"procurement_officer", "technical"})
# the regulatory watch: who reads the items, and who decides on them (kept equal to proc_watch by a test)
WATCH_READERS: frozenset[Role] = frozenset({"legal_admin", "director_general", "procurement_officer"})
WATCH_VALIDATORS: frozenset[Role] = frozenset({"legal_admin"})
# internal rules (#62): who decides on them (kept equal to proc_rules.INTERNAL_ROLES by a test) and who records
# AFI's internal notes and amendment links (the legal administrator)
INTERNAL_RULE_DECIDERS: frozenset[Role] = frozenset({"legal_admin", "director_general"})
LEGAL_RECORDERS: frozenset[Role] = frozenset({"legal_admin"})
# who reads the web sources queue and decides on a flagged page
SOURCE_REVIEWERS: frozenset[Role] = frozenset({"dalila_admin"})
# who confirms the activity rules of a zone, and who may read and check them
ACTIVITY_REVIEWERS: frozenset[Role] = frozenset({"dalila_admin"})
ACTIVITY_READERS: frozenset[Role] = frozenset({"dalila_admin", "afi_agent"})
# AFI's whole tracking table: confidential, bulk
EXPORT_TRACKING: frozenset[Role] = frozenset({"procurement_officer", "director_general"})
# who reads the Dalila map (#198): internal data (prices in a zone sheet); never PUBLIC
DALILA_MAP_READERS: frozenset[Role] = frozenset({"dalila_admin", "afi_agent"})
# who may speak to the Rassed dock (#61): the Director General only
VOICE_USERS: frozenset[Role] = frozenset({"director_general"})
# who reads the Dalila insights dashboard (#36): what visitors ask for; never PUBLIC, though the conversation is
DALILA_INSIGHT_READERS: frozenset[Role] = frozenset({"dalila_admin", "afi_agent"})
# who reads the Dalila Monday brief in the drafts queue (#40): the same readers; proc_drafts filters by kind
DALILA_BRIEF_READERS: frozenset[Role] = DALILA_INSIGHT_READERS

# who reads the inference cost view (#23): the platform admin and the Director General; never PUBLIC
COST_READERS: frozenset[Role] = frozenset({"super_admin", "director_general"})

# the modules of app.api.MODULES (kept in step by a test): each has a public GET /health/{module}
_HEALTH_MODULES = (
    "inference", "language", "voice", "retrieval", "guards", "identity", "audit", "insights", "ocr",
    "proc_importers", "proc_rules", "proc_legal", "proc_contracts", "proc_or", "proc_drafts",
    "proc_execution", "proc_assistant", "dalila_data", "proc_watch",
    "dalila_sources",
    "dalila_activities", "dalila_ontology", "dalila_semantic", "dalila_conversation",
    "dalila_widget", "admin_console",
)

POLICY: dict[tuple[str, str], Rule] = {
    ("GET", "/"): PUBLIC,
    ("GET", "/health"): PUBLIC,
    ("GET", "/ready"): PUBLIC,
    **{("GET", f"/health/{name}"): PUBLIC for name in _HEALTH_MODULES},
    ("GET", "/dalila/study"): PUBLIC,  # anonymous visitors; no personal or confidential data
    ("GET", "/dalila/activities/zone"): ACTIVITY_READERS,
    ("GET", "/dalila/activities/check"): ACTIVITY_READERS,
    ("GET", "/dalila/activities/neighbour-check"): ACTIVITY_READERS,
    ("POST", "/dalila/activities/rows"): ACTIVITY_REVIEWERS,
    ("POST", "/dalila/activities/rows/edit"): ACTIVITY_REVIEWERS,
    ("POST", "/dalila/activities/rows/reject"): ACTIVITY_REVIEWERS,
    ("POST", "/dalila/activities/zone/confirm"): ACTIVITY_REVIEWERS,
    ("GET", "/dalila/zones"): DALILA_MAP_READERS,
    ("GET", "/dalila/zones/{zone_code}"): DALILA_MAP_READERS,
    ("GET", "/dalila/zones/{zone_code}/lots"): DALILA_MAP_READERS,
    ("GET", "/dalila/lots/{lot_id}"): DALILA_MAP_READERS,
    ("POST", "/auth/login"): PUBLIC,
    ("POST", "/auth/invitations/accept"): PUBLIC,
    ("POST", "/auth/login/code"): PUBLIC,
    ("GET", "/auth/enrolment"): PUBLIC,
    ("POST", "/auth/enrolment"): PUBLIC,
    ("GET", "/auth/me"): ANY_SESSION,
    ("POST", "/auth/logout"): ANY_SESSION,
    ("POST", "/admin/invitations"): frozenset({"super_admin"}),
    ("GET", "/admin/modules"): frozenset({"super_admin"}),  # #22: no business data, only call metrics
    ("GET", "/admin/modules/{module}"): frozenset({"super_admin"}),
    ("PUT", "/admin/modules/{module}/log-level"): frozenset({"super_admin"}),
    ("GET", "/inference/costs"): COST_READERS,
    ("GET", "/admin/sign-ins"): frozenset({"super_admin"}),
    ("GET", "/tenders"): READ_TENDERS,
    ("PUT", "/tenders/{n}/location"): frozenset({"procurement_officer"}),
    ("GET", "/tenders/{n}/location/history"): READ_TENDERS,
    ("GET", "/plan/matching"): READ_TENDERS,
    ("PUT", "/tenders/{n}/plan-link"): frozenset({"procurement_officer"}),
    ("GET", "/tenders/{n}/plan-link/history"): READ_TENDERS,
    ("GET", "/alerts"): READ_TENDERS,
    ("GET", "/tenders/{n}/alerts"): READ_TENDERS,
    ("GET", "/alerts/stored"): READ_TENDERS,
    ("GET", "/alerts/integrity"): frozenset({"procurement_officer", "director_general"}),
    ("GET", "/alerts/{alert_id}/history"): READ_TENDERS,
    ("GET", "/lots/{lot_id}/events"): READ_TENDERS,
    ("POST", "/lots/{lot_id}/events"): frozenset({"procurement_officer", "committee_secretariat"}),
    ("POST", "/alerts/{alert_id}/acknowledge"): frozenset({"procurement_officer", "director_general"}),
    # the contract record holds offers and amounts (confidential): read by those who steer, written by the officer
    ("POST", "/lots/{lot_id}/record/entries"): frozenset({"procurement_officer"}),
    ("GET", "/lots/{lot_id}/record/entries"): PLANNING,
    ("GET", "/lots/{lot_id}/record"): PLANNING,
    ("GET", "/tenders/{n}/risk"): PLANNING,
    ("POST", "/or/schedule"): PLANNING,
    ("POST", "/or/what-if"): PLANNING,
    ("POST", "/or/plan-schedule"): PLANNING,
    ("POST", "/or/assignments"): PLANNING,
    ("POST", "/or/payment-schedule"): PLANNING,
    ("GET", "/or/backtest"): PLANNING,
    ("GET", "/tenders/{n}/save"): PLANNING,
    ("GET", "/or/save"): PLANNING,
    ("GET", "/rules/penalty"): READ_TENDERS | {"legal_admin"},
    ("GET", "/audit/events"): frozenset({"director_general"}),
    ("GET", "/audit/events/{event_id}"): frozenset({"director_general"}),
    ("GET", "/drafts"): READ_TENDERS | DALILA_BRIEF_READERS,
    ("GET", "/drafts/{draft_id}"): READ_TENDERS | DALILA_BRIEF_READERS,
    ("GET", "/drafts/{draft_id}/document"): READ_TENDERS | DALILA_BRIEF_READERS,
    ("POST", "/drafts/reminders"): DRAFT_EDITORS,
    ("POST", "/drafts/opening-checklists"): DRAFT_EDITORS,
    ("POST", "/drafts/opening-minutes"): DRAFT_EDITORS,
    ("POST", "/drafts/dg-syntheses"): DRAFT_EDITORS,
    ("POST", "/drafts/{draft_id}/edit"): DRAFT_EDITORS,
    ("POST", "/drafts/{draft_id}/validate"): DRAFT_VALIDATORS,
    ("POST", "/drafts/{draft_id}/discard"): DRAFT_VALIDATORS,
    ("GET", "/execution/penalties"): READ_TENDERS | {"legal_admin"},
    ("GET", "/execution/exposure"): READ_TENDERS | {"legal_admin"},
    ("GET", "/execution/contracts/{ref}/deliveries"): READ_TENDERS,
    ("POST", "/execution/contracts/{ref}/deliveries"): DELIVERY_RECORDERS,
    ("POST", "/execution/contracts/{ref}/penalty-letter"): DRAFT_EDITORS,
    ("POST", "/execution/contracts/{ref}/formal-notice"): DRAFT_EDITORS,
    ("POST", "/execution/analysis"): READ_TENDERS | {"legal_admin"},
    ("GET", "/execution/contracts/{ref}/analysis"): READ_TENDERS | {"legal_admin"},
    ("GET", "/legal/texts"): READ_TENDERS | {"legal_admin"},
    ("GET", "/legal/texts/{text_id}/articles/{article}"): READ_TENDERS | {"legal_admin"},
    ("GET", "/legal/search"): READ_TENDERS | {"legal_admin"},
    ("GET", "/legal/notes"): READ_TENDERS | {"legal_admin"},
    ("POST", "/legal/notes"): LEGAL_RECORDERS,
    ("POST", "/legal/notes/{note_id}/receive"): LEGAL_RECORDERS,
    ("GET", "/legal/amendments/{text_id}"): READ_TENDERS | {"legal_admin"},
    ("POST", "/legal/amendments/{text_id}"): LEGAL_RECORDERS,
    ("GET", "/rules/internal"): READ_TENDERS | {"legal_admin"},
    ("GET", "/rules/internal/{rule_id}/decisions"): READ_TENDERS | {"legal_admin"},
    ("POST", "/rules/internal/{rule_id}/validate"): INTERNAL_RULE_DECIDERS,
    ("POST", "/rules/internal/{rule_id}/deactivate"): INTERNAL_RULE_DECIDERS,
    ("POST", "/rules/internal/{rule_id}/undo"): INTERNAL_RULE_DECIDERS,
    ("GET", "/dashboard/rassed"): READ_TENDERS,
    ("GET", "/exports/tracking"): EXPORT_TRACKING,
    ("GET", "/dashboard/dalila"): DALILA_INSIGHT_READERS,
    ("GET", "/dashboard/dalila/phase-two"): DALILA_INSIGHT_READERS,
    ("GET", "/dashboard/rassed/phase-two"): READ_TENDERS,
    ("GET", "/dashboard/rassed/forecast"): READ_TENDERS,
    ("POST", "/dashboard/rassed/ask"): READ_TENDERS,
    # the briefing: reading roles; a reminder draft is decided inside the contract from the roles
    ("POST", "/assistant/briefing"): READ_TENDERS,
    # the morning briefing (#88): delivered to the Director General, so read by that role only
    ("GET", "/assistant/morning-briefing"): frozenset({"director_general"}),
    ("GET", "/assistant/morning-briefing/audio"): frozenset({"director_general"}),
    # push to talk (#61): the Director General's voice commands and the dictation mic of the assistants
    ("POST", "/voice/transcribe"): READ_TENDERS,
    ("GET", "/watch/items"): WATCH_READERS,
    ("POST", "/watch/items/{item_id}/decision"): WATCH_VALIDATORS,
    ("GET", "/dalila/sources"): SOURCE_REVIEWERS,
    ("GET", "/dalila/sources/runs"): SOURCE_REVIEWERS,
    ("GET", "/dalila/sources/documents"): SOURCE_REVIEWERS,
    ("GET", "/dalila/sources/documents/{document_id}"): SOURCE_REVIEWERS,
    ("POST", "/dalila/sources/documents/{document_id}/decision"): SOURCE_REVIEWERS,
    ("POST", "/assistant/ask"): READ_TENDERS,
    ("POST", "/preparation"): READ_TENDERS,
    ("POST", "/preparation/checklist"): DRAFT_EDITORS,
    # forgetting a conversation: the reading roles that can hold one
    ("POST", "/assistant/conversations/reset"): READ_TENDERS,
    # Dalila's guided conversation: the visitor is not signed in, so both routes are public
    ("POST", "/dalila/conversation"): PUBLIC,
    ("POST", "/dalila/conversation/resume"): PUBLIC,
    # Dalila by voice (#34): a visitor has no session; the device id keys the consent and a per-minute limit
    ("POST", "/dalila/conversation/spoken"): PUBLIC,
    ("POST", "/voice/visitor/transcribe"): PUBLIC,
    ("DELETE", "/dalila/conversation/{conversation_id}"): PUBLIC,
    # Dalila's free-text assistant: the visitor has no session; the device id keys the memory and a per-minute limit,
    # the spoken turn also needs the voice notice version in its header
    ("POST", "/dalila/assistant"): PUBLIC,
    ("POST", "/dalila/assistant/spoken"): PUBLIC,
    ("DELETE", "/dalila/assistant/{conversation_id}"): PUBLIC,
    # the public widget and its legacy route: the key and the origin are checked inside the module
    ("POST", "/dalila/widget/ask"): PUBLIC,
    ("OPTIONS", "/dalila/widget/ask"): PUBLIC,
    ("POST", "/dalila/widget/spoken"): PUBLIC,
    ("OPTIONS", "/dalila/widget/spoken"): PUBLIC,
    ("POST", "/carte/chatbot"): PUBLIC,
    ("OPTIONS", "/carte/chatbot"): PUBLIC,
    # the push-to-talk turn of the Director General's dock: audio in, a transcript out, nothing kept
    ("POST", "/voice/turns"): VOICE_USERS,
}


def _inner_routes(entry):
    """The routes an entry holds: a router or mount has `routes`; the installed FastAPI wraps an included router in
    an entry exposing it as `original_router` (older versions: `router`)."""
    for holder in (entry, getattr(entry, "original_router", None), getattr(entry, "router", None)):
        inner = getattr(holder, "routes", None)
        if inner:
            return inner
    return None


def api_routes(routes) -> list[tuple[str, str]]:
    """(method, path) of every APIRoute, walking into routers, mounts and the wrappers FastAPI keeps for them."""
    found: list[tuple[str, str]] = []
    for entry in routes:
        if isinstance(entry, APIRoute):
            found.extend((method, entry.path) for method in sorted(entry.methods))
            continue
        if inner := _inner_routes(entry):
            found.extend(api_routes(inner))
    return found


def enforce_access(request: Request) -> None:
    """Refuse the request unless the session and the role allow the matched route. Runs once per request."""
    if getattr(request.state, "access_checked", False):
        return
    request.state.access_checked = True
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    rule: Rule = DENY if not path else POLICY.get((request.method, path), DENY)
    if rule == PUBLIC:
        return
    user = session_user(request)
    if user is None:
        raise HTTPException(401, "Session requise.")
    request.state.user = user
    if rule == ANY_SESSION:
        return
    if isinstance(rule, str) or not has_any_role(user, rule):
        raise HTTPException(403, "Accès refusé pour votre rôle.")
