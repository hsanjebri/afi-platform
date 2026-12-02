import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.access import ANY_SESSION, POLICY, PUBLIC, _inner_routes, api_routes, enforce_access
from app.api import MODULES, app
from modules.identity import contract, totp
from modules.identity.contract import MIN_PASSWORD_LENGTH, ROLES, SESSION_COOKIE, SeedRefused
from modules.identity.settings import get_identity_settings
from modules.identity.testing import (
    DEFAULT_PASSWORD,
    add_account,
    current_code,
    enrol_super_admin,
    sign_in,
    sign_in_super_admin,
    signed_in_client,
    use_memory_identity,
)

BUSINESS_ROUTES = [
    ("GET", "/tenders"), ("GET", "/alerts"), ("GET", "/tenders/{n}/alerts"), ("GET", "/alerts/stored"),
    ("GET", "/alerts/integrity"), ("GET", "/alerts/{alert_id}/history"), ("POST", "/lots/{lot_id}/events"), ("GET", "/lots/{lot_id}/events"),
    ("POST", "/alerts/{alert_id}/acknowledge"), ("GET", "/tenders/{n}/risk"), ("POST", "/or/schedule"),
    ("POST", "/or/what-if"), ("POST", "/or/plan-schedule"), ("POST", "/or/assignments"), ("POST", "/or/payment-schedule"),
    ("GET", "/or/backtest"), ("GET", "/tenders/{n}/save"), ("GET", "/or/save"),
    ("GET", "/rules/penalty"), ("PUT", "/tenders/{n}/location"), ("GET", "/tenders/{n}/location/history"),
    ("GET", "/plan/matching"), ("PUT", "/tenders/{n}/plan-link"), ("GET", "/tenders/{n}/plan-link/history"),
    ("POST", "/lots/{lot_id}/record/entries"), ("GET", "/lots/{lot_id}/record/entries"), ("GET", "/lots/{lot_id}/record"),
]
IDENTITY_ROUTES = [
    ("POST", "/auth/login"), ("POST", "/auth/logout"), ("GET", "/auth/me"), ("POST", "/auth/invitations/accept"),
    ("POST", "/admin/invitations"), ("POST", "/auth/login/code"), ("GET", "/auth/enrolment"),
    ("POST", "/auth/enrolment"), ("GET", "/admin/sign-ins"),
]
AUDIT_ROUTES = [("GET", "/audit/events"), ("GET", "/audit/events/{event_id}")]
DRAFT_ROUTES = [
    ("GET", "/drafts"), ("GET", "/drafts/{draft_id}"), ("GET", "/drafts/{draft_id}/document"),
    ("POST", "/drafts/reminders"), ("POST", "/drafts/dg-syntheses"), ("POST", "/drafts/{draft_id}/edit"),
    ("POST", "/drafts/{draft_id}/validate"), ("POST", "/drafts/{draft_id}/discard"),
]
EXECUTION_ROUTES = [
    ("GET", "/execution/penalties"), ("GET", "/execution/exposure"),
    ("GET", "/execution/contracts/{ref}/deliveries"), ("POST", "/execution/contracts/{ref}/deliveries"),
    ("POST", "/execution/contracts/{ref}/penalty-letter"), ("POST", "/execution/contracts/{ref}/formal-notice"),
    ("POST", "/execution/analysis"), ("GET", "/execution/contracts/{ref}/analysis"),
]
LEGAL_ROUTES = [
    ("GET", "/legal/texts"), ("GET", "/legal/texts/{text_id}/articles/{article}"), ("GET", "/legal/search"),
    ("GET", "/legal/notes"), ("POST", "/legal/notes"), ("POST", "/legal/notes/{note_id}/receive"),
    ("GET", "/legal/amendments/{text_id}"), ("POST", "/legal/amendments/{text_id}"),
    ("GET", "/rules/internal"), ("GET", "/rules/internal/{rule_id}/decisions"),
    ("POST", "/rules/internal/{rule_id}/validate"), ("POST", "/rules/internal/{rule_id}/deactivate"),
    ("POST", "/rules/internal/{rule_id}/undo"),
]
ASSISTANT_ROUTES = [("POST", "/assistant/briefing"), ("POST", "/voice/transcribe"),
                    ("GET", "/assistant/morning-briefing"), ("GET", "/assistant/morning-briefing/audio")]
WATCH_ROUTES = [("GET", "/watch/items"), ("POST", "/watch/items/{item_id}/decision")]
DALILA_SOURCES_ROUTES = [
    ("GET", "/dalila/sources"), ("GET", "/dalila/sources/runs"), ("GET", "/dalila/sources/documents"),
    ("GET", "/dalila/sources/documents/{document_id}"), ("POST", "/dalila/sources/documents/{document_id}/decision"),
]
DALILA_ACTIVITIES_ROUTES = [
    ("GET", "/dalila/activities/zone"), ("GET", "/dalila/activities/check"),
    ("GET", "/dalila/activities/neighbour-check"), ("POST", "/dalila/activities/rows"),
    ("POST", "/dalila/activities/rows/edit"), ("POST", "/dalila/activities/rows/reject"),
    ("POST", "/dalila/activities/zone/confirm"),
]
DALILA_MAP_ROUTES = [
    ("GET", "/dalila/zones"), ("GET", "/dalila/zones/{zone_code}"), ("GET", "/dalila/zones/{zone_code}/lots"),
    ("GET", "/dalila/lots/{lot_id}"),
]
DALILA_INSIGHT_ROUTES = [("GET", "/dashboard/dalila"), ("GET", "/dashboard/dalila/phase-two")]
SAMPLE_PARAMS = {"n": "1", "lot_id": "1.1", "alert_id": "abc", "event_id": "abc", "draft_id": "999", "ref": "S-404",
                 "text_id": "fictif-x", "article": "1", "note_id": "note-x", "rule_id": "evaluation_target",
                 "item_id": "999", "document_id": "999", "zone_code": "999", "module": "proc_or"}
GUARDED = sorted(key for key, rule in POLICY.items() if rule != PUBLIC)
NON_PUBLIC_NON_ADMIN = [key for key in GUARDED if key[1] not in ("/auth/me", "/auth/logout")]


def call(client, method, template):
    path = template.format(**SAMPLE_PARAMS)
    return client.request(method, path, json={}) if method in ("POST", "PUT") else client.request(method, path)


def test_policy_covers_every_route_exactly():
    found = api_routes(app.routes)
    assert set(found) == set(POLICY) and len(found) == len(set(found))
    assert set(BUSINESS_ROUTES + IDENTITY_ROUTES + AUDIT_ROUTES + DRAFT_ROUTES + EXECUTION_ROUTES + LEGAL_ROUTES
               + ASSISTANT_ROUTES + WATCH_ROUTES + DALILA_SOURCES_ROUTES
               + DALILA_ACTIVITIES_ROUTES + DALILA_MAP_ROUTES + DALILA_INSIGHT_ROUTES) <= set(found)
    assert {k for k in POLICY if k[1].startswith("/health/")} == {("GET", f"/health/{m}") for m in MODULES}
    assert _leaves(app.routes) <= {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def _leaves(routes) -> set[str]:
    """Paths of the entries that are neither an APIRoute nor a holder of routes."""
    out: set[str] = set()
    for entry in routes:
        if inner := _inner_routes(entry):
            out |= _leaves(inner)
        elif not isinstance(entry, APIRoute):
            out.add(entry.path)
    return out


def test_unlisted_route_is_refused(monkeypatch):
    other = FastAPI(dependencies=[Depends(enforce_access)])

    @other.get("/not-in-policy")
    def not_in_policy() -> dict:
        return {"secret": 1}

    assert TestClient(other).get("/not-in-policy").status_code == 401
    for roles in (["procurement_officer"], ["super_admin"]):
        client, _ = signed_in_client(other, monkeypatch, roles)
        assert client.get("/not-in-policy").status_code == 403


@pytest.mark.parametrize(("method", "template"), GUARDED)
def test_business_routes_refuse_without_session(monkeypatch, method, template):
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, ["procurement_officer"])
    live = contract.login(user.email, password)
    contract.logout(live.token)
    expired = contract.login(user.email, password, now=datetime.now(UTC) - timedelta(hours=100))
    for token in (None, "forged-token", live.token, expired.token):
        client = TestClient(app, base_url="https://testserver")
        if token:
            client.cookies.set(SESSION_COOKIE, token)
        assert call(client, method, template).status_code == 401, token


@pytest.mark.parametrize(("method", "template"), BUSINESS_ROUTES + AUDIT_ROUTES)
def test_super_admin_sees_no_business_data(monkeypatch, method, template):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    assert call(client, method, template).status_code == 403


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(("method", "template"), NON_PUBLIC_NON_ADMIN)
def test_matrix_refuses_and_allows(monkeypatch, method, template, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    status = call(client, method, template).status_code
    rule = POLICY[(method, template)]
    if rule == ANY_SESSION or role in rule:
        assert status not in (401, 403)
    else:
        assert status == 403


def test_validation_errors_are_redacted_on_the_app():
    client = TestClient(app)
    r = client.post("/auth/login", json={"password": "very-secret-pass-123"})
    assert r.status_code == 422 and "very-secret-pass-123" not in r.text and "input" not in r.text
    r = client.post("/auth/login", content="password=very-secret-pass-123", headers={"content-type": "text/plain"})
    assert r.status_code == 422 and "very-secret-pass-123" not in r.text and "input" not in r.text


def test_public_routes_answer_anonymously():
    client = TestClient(app)
    for path in ("/health", "/health/identity", "/docs"):
        assert client.get(path).status_code == 200
    assert client.get("/", follow_redirects=False).status_code == 307


def test_startup_seeds_super_admin(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", DEFAULT_PASSWORD)
    get_identity_settings.cache_clear()
    secret = b""
    for _ in range(2):
        with TestClient(app, base_url="https://testserver") as client:
            step = client.post("/auth/login", json={"email": "root@example.test", "password": DEFAULT_PASSWORD})
            assert step.status_code == 202
            if step.json()["step"] == "enrol":
                secret = totp.from_base32(client.get("/auth/enrolment").json()["secret"])
                assert client.post("/auth/enrolment", json={"code": current_code(secret)}).status_code == 200
            else:
                later = current_code(secret, datetime.now(UTC) + timedelta(seconds=30))  # the enrolment used this step
                assert client.post("/auth/login/code", json={"code": later}).status_code == 200
            assert client.get("/auth/me").json()["roles"] == ["super_admin"]
    assert sum("super_admin" in rec.user.roles for rec in repo._users.values()) == 1


def test_startup_proceeds_with_weak_password_when_super_admin_exists(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", DEFAULT_PASSWORD)
    get_identity_settings.cache_clear()
    with TestClient(app, base_url="https://testserver"):
        pass
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", "x" * (MIN_PASSWORD_LENGTH - 1))
    get_identity_settings.cache_clear()
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/health").status_code == 200
        # the super admin signs in with a code: enrol the seeded account, then password + code
        admin = next(rec.user for rec in repo._users.values() if "super_admin" in rec.user.roles)
        secret = enrol_super_admin(repo, admin)
        sign_in_super_admin(client, "root@example.test", DEFAULT_PASSWORD, secret)
        assert client.get("/auth/me").json()["roles"] == ["super_admin"]
    assert sum("super_admin" in rec.user.roles for rec in repo._users.values()) == 1


def test_startup_refuses_weak_password_without_super_admin(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    weak = "x" * (MIN_PASSWORD_LENGTH - 1)
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", weak)
    get_identity_settings.cache_clear()
    with pytest.raises(SeedRefused) as exc:
        with TestClient(app):
            pass
    assert weak not in str(exc.value)
    assert not repo._users


def test_startup_without_configuration_starts(monkeypatch, caplog):
    def boom(*a, **k):
        raise AssertionError("repository touched")

    monkeypatch.setattr("modules.identity.service.repository", boom)
    with caplog.at_level(logging.WARNING):
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
    assert "non configuré" in caplog.text


def test_startup_refuses_half_configuration(monkeypatch):
    use_memory_identity(monkeypatch)
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    get_identity_settings.cache_clear()
    with pytest.raises(SeedRefused) as exc:
        with TestClient(app):
            pass
    assert DEFAULT_PASSWORD not in str(exc.value)


# The permission matrix transcribed by hand from the plan, independent of app.access.
_ALL_BUSINESS = frozenset({
    "procurement_officer", "committee_secretariat", "evaluation_member", "technical", "finance", "director_general",
    "legal_admin", "dalila_admin", "afi_agent",
})
_READ = frozenset({
    "procurement_officer", "committee_secretariat", "evaluation_member", "technical", "finance", "director_general",
})
_PLAN = frozenset({"procurement_officer", "committee_secretariat", "director_general"})
_HEALTH = ("inference", "language", "voice", "retrieval", "guards", "identity", "audit", "insights", "ocr",
           "proc_importers", "proc_rules", "proc_legal", "proc_contracts", "proc_or", "proc_drafts",
           "proc_execution", "proc_assistant", "dalila_data", "proc_watch", "dalila_sources",
           "dalila_activities", "dalila_ontology", "dalila_semantic", "dalila_conversation",
           "dalila_widget", "admin_console")
LITERAL_MATRIX: dict[tuple[str, str], object] = {
    ("GET", "/"): "public",
    ("GET", "/health"): "public",
    ("GET", "/ready"): "public",
    **{("GET", f"/health/{m}"): "public" for m in _HEALTH},
    ("GET", "/exports/tracking"): frozenset({"procurement_officer", "director_general"}),
    ("GET", "/dalila/study"): "public",
    ("GET", "/dalila/activities/zone"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dalila/activities/check"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dalila/activities/neighbour-check"): frozenset({"dalila_admin", "afi_agent"}),
    ("POST", "/dalila/activities/rows"): frozenset({"dalila_admin"}),
    ("POST", "/dalila/activities/rows/edit"): frozenset({"dalila_admin"}),
    ("POST", "/dalila/activities/rows/reject"): frozenset({"dalila_admin"}),
    ("POST", "/dalila/activities/zone/confirm"): frozenset({"dalila_admin"}),
    ("GET", "/dalila/zones"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dalila/zones/{zone_code}"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dalila/zones/{zone_code}/lots"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dalila/lots/{lot_id}"): frozenset({"dalila_admin", "afi_agent"}),
    ("POST", "/auth/login"): "public",
    ("POST", "/auth/invitations/accept"): "public",
    ("POST", "/auth/login/code"): "public",
    ("GET", "/auth/enrolment"): "public",
    ("POST", "/auth/enrolment"): "public",
    ("GET", "/auth/me"): "any_session",
    ("POST", "/auth/logout"): "any_session",
    ("POST", "/admin/invitations"): frozenset({"super_admin"}),
    ("GET", "/admin/modules"): frozenset({"super_admin"}),
    ("GET", "/admin/modules/{module}"): frozenset({"super_admin"}),
    ("PUT", "/admin/modules/{module}/log-level"): frozenset({"super_admin"}),
    ("GET", "/inference/costs"): frozenset({"super_admin", "director_general"}),
    ("GET", "/admin/sign-ins"): frozenset({"super_admin"}),
    ("GET", "/tenders"): _READ,
    ("PUT", "/tenders/{n}/location"): frozenset({"procurement_officer"}),
    ("GET", "/tenders/{n}/location/history"): _READ,
    ("GET", "/plan/matching"): _READ,
    ("PUT", "/tenders/{n}/plan-link"): frozenset({"procurement_officer"}),
    ("GET", "/tenders/{n}/plan-link/history"): _READ,
    ("GET", "/alerts"): _READ,
    ("GET", "/tenders/{n}/alerts"): _READ,
    ("GET", "/alerts/stored"): _READ,
    ("GET", "/alerts/integrity"): frozenset({"procurement_officer", "director_general"}),
    ("GET", "/alerts/{alert_id}/history"): _READ,
    ("GET", "/lots/{lot_id}/events"): _READ,
    ("POST", "/lots/{lot_id}/events"): frozenset({"procurement_officer", "committee_secretariat"}),
    ("POST", "/alerts/{alert_id}/acknowledge"): frozenset({"procurement_officer", "director_general"}),
    ("POST", "/lots/{lot_id}/record/entries"): frozenset({"procurement_officer"}),
    ("GET", "/lots/{lot_id}/record/entries"): _PLAN,
    ("GET", "/lots/{lot_id}/record"): _PLAN,
    ("GET", "/tenders/{n}/risk"): _PLAN,
    ("POST", "/or/schedule"): _PLAN,
    ("POST", "/or/what-if"): _PLAN,
    ("POST", "/or/plan-schedule"): _PLAN,
    ("POST", "/or/assignments"): _PLAN,
    ("POST", "/or/payment-schedule"): _PLAN,
    ("GET", "/or/backtest"): _PLAN,
    ("GET", "/tenders/{n}/save"): _PLAN,
    ("GET", "/or/save"): _PLAN,
    ("GET", "/rules/penalty"): _READ | {"legal_admin"},
    ("GET", "/audit/events"): frozenset({"director_general"}),
    ("GET", "/audit/events/{event_id}"): frozenset({"director_general"}),
    ("GET", "/drafts"): _READ | {"dalila_admin", "afi_agent"},  # Dalila Monday brief readers (#40)
    ("GET", "/drafts/{draft_id}"): _READ | {"dalila_admin", "afi_agent"},  # Dalila Monday brief readers (#40)
    ("GET", "/drafts/{draft_id}/document"): _READ | {"dalila_admin", "afi_agent"},  # Dalila Monday brief readers (#40)
    ("POST", "/drafts/reminders"): _PLAN,
    ("POST", "/drafts/opening-checklists"): _PLAN,
    ("POST", "/drafts/opening-minutes"): _PLAN,
    ("POST", "/drafts/dg-syntheses"): _PLAN,
    ("POST", "/drafts/{draft_id}/edit"): _PLAN,
    ("POST", "/drafts/{draft_id}/validate"): frozenset({"procurement_officer", "director_general"}),
    ("POST", "/drafts/{draft_id}/discard"): frozenset({"procurement_officer", "director_general"}),
    ("GET", "/execution/penalties"): _READ | {"legal_admin"},
    ("GET", "/execution/exposure"): _READ | {"legal_admin"},
    ("GET", "/execution/contracts/{ref}/deliveries"): _READ,
    ("POST", "/execution/contracts/{ref}/deliveries"): frozenset({"procurement_officer", "technical"}),
    ("POST", "/execution/contracts/{ref}/penalty-letter"): _PLAN,
    ("POST", "/execution/contracts/{ref}/formal-notice"): _PLAN,
    ("POST", "/execution/analysis"): _READ | {"legal_admin"},
    ("GET", "/execution/contracts/{ref}/analysis"): _READ | {"legal_admin"},
    ("GET", "/legal/texts"): _READ | {"legal_admin"},
    ("GET", "/legal/texts/{text_id}/articles/{article}"): _READ | {"legal_admin"},
    ("GET", "/legal/search"): _READ | {"legal_admin"},
    ("GET", "/legal/notes"): _READ | {"legal_admin"},
    ("POST", "/legal/notes"): frozenset({"legal_admin"}),
    ("POST", "/legal/notes/{note_id}/receive"): frozenset({"legal_admin"}),
    ("GET", "/legal/amendments/{text_id}"): _READ | {"legal_admin"},
    ("POST", "/legal/amendments/{text_id}"): frozenset({"legal_admin"}),
    ("GET", "/rules/internal"): _READ | {"legal_admin"},
    ("GET", "/rules/internal/{rule_id}/decisions"): _READ | {"legal_admin"},
    ("POST", "/rules/internal/{rule_id}/validate"): frozenset({"legal_admin", "director_general"}),
    ("POST", "/rules/internal/{rule_id}/deactivate"): frozenset({"legal_admin", "director_general"}),
    ("POST", "/rules/internal/{rule_id}/undo"): frozenset({"legal_admin", "director_general"}),
    ("GET", "/dashboard/rassed"): _READ,
    ("GET", "/dashboard/dalila"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dashboard/dalila/phase-two"): frozenset({"dalila_admin", "afi_agent"}),
    ("GET", "/dashboard/rassed/phase-two"): _READ,
    ("GET", "/dashboard/rassed/forecast"): _READ,
    ("POST", "/dashboard/rassed/ask"): _READ,
    ("POST", "/assistant/briefing"): _READ,
    ("POST", "/voice/transcribe"): _READ,
    ("GET", "/assistant/morning-briefing"): {"director_general"},
    ("GET", "/assistant/morning-briefing/audio"): {"director_general"},
    ("GET", "/watch/items"): frozenset({"legal_admin", "director_general", "procurement_officer"}),
    ("POST", "/watch/items/{item_id}/decision"): frozenset({"legal_admin"}),
    ("GET", "/dalila/sources"): frozenset({"dalila_admin"}),
    ("GET", "/dalila/sources/runs"): frozenset({"dalila_admin"}),
    ("GET", "/dalila/sources/documents"): frozenset({"dalila_admin"}),
    ("GET", "/dalila/sources/documents/{document_id}"): frozenset({"dalila_admin"}),
    ("POST", "/dalila/sources/documents/{document_id}/decision"): frozenset({"dalila_admin"}),
    ("POST", "/assistant/ask"): _READ,
    ("POST", "/assistant/conversations/reset"): _READ,
    ("POST", "/dalila/conversation"): "public",
    ("POST", "/dalila/conversation/resume"): "public",
    ("POST", "/dalila/conversation/spoken"): "public",
    ("POST", "/voice/visitor/transcribe"): "public",
    ("DELETE", "/dalila/conversation/{conversation_id}"): "public",
    ("POST", "/dalila/assistant"): "public",
    ("POST", "/dalila/assistant/spoken"): "public",
    ("DELETE", "/dalila/assistant/{conversation_id}"): "public",
    ("POST", "/dalila/widget/ask"): "public",
    ("OPTIONS", "/dalila/widget/ask"): "public",
    ("POST", "/dalila/widget/spoken"): "public",
    ("OPTIONS", "/dalila/widget/spoken"): "public",
    ("POST", "/carte/chatbot"): "public",
    ("OPTIONS", "/carte/chatbot"): "public",
    ("POST", "/voice/turns"): frozenset({"director_general"}),
    ("POST", "/preparation"): _READ,
    ("POST", "/preparation/checklist"): _PLAN,
}
LITERAL_ROLE_ROUTES = [
    key for key, rule in sorted(LITERAL_MATRIX.items()) if isinstance(rule, frozenset) and key[1] not in ("/admin/invitations", "/admin/sign-ins")
]


def test_literal_matrix_equals_policy():
    assert set(ROLES) == _ALL_BUSINESS | {"super_admin"}
    assert len(LITERAL_MATRIX) == len(POLICY)
    assert set(LITERAL_MATRIX) == set(POLICY)
    for key, expected in LITERAL_MATRIX.items():
        assert POLICY[key] == expected, key


@pytest.mark.parametrize(("method", "template"), LITERAL_ROLE_ROUTES)
def test_literal_matrix_through_the_app(monkeypatch, method, template):
    allowed = LITERAL_MATRIX[(method, template)]
    refused_role = sorted(set(ROLES) - allowed)[0]
    allowed_role = sorted(allowed)[0]
    client, _ = signed_in_client(app, monkeypatch, [refused_role])
    assert call(client, method, template).status_code == 403
    client, _ = signed_in_client(app, monkeypatch, [allowed_role])
    assert call(client, method, template).status_code not in (401, 403)


@pytest.mark.parametrize(("method", "template"), LITERAL_ROLE_ROUTES)
def test_literal_matrix_every_role(monkeypatch, method, template):
    allowed = LITERAL_MATRIX[(method, template)]
    for role in ROLES:
        client, _ = signed_in_client(app, monkeypatch, [role])
        status = call(client, method, template).status_code
        assert (status not in (401, 403)) == (role in allowed), role


def test_unknown_path_without_session_is_404():
    r = TestClient(app).get("/definitely-not-a-route")
    assert r.status_code == 404 and r.status_code != 200


@pytest.mark.parametrize("template", sorted({t for m, t in BUSINESS_ROUTES if m == "GET"}))
def test_head_on_business_get_route_is_405(monkeypatch, template):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    assert client.head(template.format(**SAMPLE_PARAMS)).status_code == 405


def test_deactivated_user_with_live_session_gets_401(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, ["procurement_officer"])
    grant = contract.login(user.email, password)
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, grant.token)
    assert client.get("/tenders").status_code not in (401, 403)
    rec = repo._users[user.id]
    repo._users[user.id] = rec.model_copy(update={"user": user.model_copy(update={"active": False})})
    assert client.get("/tenders").status_code == 401


@pytest.mark.parametrize("path", ["/openapi.json", "/redoc", "/docs"])
def test_schema_and_docs_are_public(path):
    assert TestClient(app).get(path).status_code == 200


def test_super_admin_can_reach_invitation_creation(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    r = client.post("/admin/invitations", json={"email": "new@example.test", "roles": ["finance"]})
    assert r.status_code not in (401, 403) and r.status_code == 201


def test_dalila_conversation_is_public():
    """A visitor has no session: the guard lets both routes through and the route's own validation answers."""
    client = TestClient(app)
    assert POLICY[("POST", "/dalila/conversation")] == PUBLIC
    assert POLICY[("DELETE", "/dalila/conversation/{conversation_id}")] == PUBLIC
    assert client.post("/dalila/conversation", json={}).status_code == 422      # not 401
    assert client.delete(f"/dalila/conversation/{'a' * 32}").status_code == 422  # missing header, not 401


def test_super_admin_needs_a_code_over_http(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, ["super_admin"])
    secret = enrol_super_admin(repo, user)
    client = TestClient(app, base_url="https://testserver")
    r = client.post("/auth/login", json={"email": user.email, "password": password})
    assert r.status_code == 202 and SESSION_COOKIE not in client.cookies
    assert client.get("/auth/me").status_code == 401
    assert client.post("/auth/login/code", json={"code": current_code(secret)}).status_code == 200
    assert client.get("/auth/me").status_code == 200
