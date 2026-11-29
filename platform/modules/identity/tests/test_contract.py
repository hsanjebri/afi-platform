from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from modules.identity import contract
from modules.identity.contract import *  # noqa: F403
from modules.identity.settings import IdentitySettings, get_identity_settings

ARGS = {"authenticate_api_key": ("k",)}
FUTURE = datetime(2030, 1, 1, tzinfo=timezone.utc)


def _user(roles):
    return User(id="u", display_name="N", email="a@example.test", roles=roles)  # noqa: F405


def _invitation(roles, expires_at=FUTURE):
    return Invitation(id="i", email="a@example.test", roles=roles, invited_by="u0", expires_at=expires_at)  # noqa: F405


def test_health_reports_ok_without_touching_the_database():
    h = contract.health()
    assert h.module == "identity" and h.status == "ok" and h.db_schema == "identity"
    assert h.details["planned"] == ["authenticate_api_key"]
    assert isinstance(h.details["super_admin_configured"], bool)
    for fn in ("login", "authenticate", "logout", "invite", "accept_invitation", "ensure_super_admin",
               "has_any_role", "current_user", "get_user", "has_role", "authenticate_api_key"):
        assert callable(getattr(contract, fn))


def test_health_reflects_the_super_admin_configuration(monkeypatch):
    get_identity_settings.cache_clear()
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", "not-a-real-password")
    try:
        assert contract.health().details["super_admin_configured"] is True
        monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", "")
        get_identity_settings.cache_clear()
        assert contract.health().details["super_admin_configured"] is False
    finally:
        get_identity_settings.cache_clear()


@pytest.mark.parametrize("fn", contract.PLANNED)
def test_only_api_keys_are_still_a_stub(fn):
    assert set(ARGS) == set(contract.PLANNED)
    with pytest.raises(NotImplementedError):
        getattr(contract, fn)(*ARGS[fn])


def test_roles_are_the_architecture_roles():
    assert set(ROLES) == {  # noqa: F405
        "super_admin", "dalila_admin", "afi_agent", "procurement_officer", "committee_secretariat",
        "evaluation_member", "technical", "finance", "director_general", "legal_admin",
    }
    assert len(ROLES) == 10  # noqa: F405


def test_alert_audience_roles_still_exist():
    assert "director_general" in ROLES and "procurement_officer" in ROLES  # noqa: F405


def test_placeholder_roles_are_gone():
    for r in ("commission_member", "viewer", "admin"):
        assert r not in ROLES  # noqa: F405


def test_super_admin_sees_no_business_data():
    assert "super_admin" not in BUSINESS_ROLES  # noqa: F405
    assert len(BUSINESS_ROLES) == 9  # noqa: F405


def test_user_roles_rules():
    with pytest.raises(ValidationError):
        _user([])
    with pytest.raises(ValidationError):
        _user(["finance", "finance"])
    with pytest.raises(ValidationError):
        _user(["super_admin", "director_general"])
    with pytest.raises(ValidationError):
        _user(["boss"])
    assert _user(["super_admin"]).roles == ["super_admin"]
    assert _user(["procurement_officer", "finance"]).roles == ["procurement_officer", "finance"]


def test_invitation_roles_rules():
    with pytest.raises(ValidationError):
        _invitation([])
    with pytest.raises(ValidationError):
        _invitation(["finance", "finance"])
    with pytest.raises(ValidationError):
        _invitation(["super_admin", "director_general"])
    with pytest.raises(ValidationError):
        _invitation(["boss"])
    with pytest.raises(ValidationError):
        _invitation(["finance"], expires_at=datetime(2030, 1, 1))
    assert _invitation(["super_admin"]).used_at is None
    assert _invitation(["procurement_officer", "finance"]).expires_at == FUTURE


def test_integrators_have_no_roles():
    assert "roles" not in ApiClient.model_fields  # noqa: F405


def test_constants():
    assert (MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH) == (12, 256)  # noqa: F405
    assert (MAX_EMAIL_LENGTH, MAX_DISPLAY_NAME_LENGTH) == (254, 120)  # noqa: F405
    assert SESSION_COOKIE == "afi_session"  # noqa: F405
    assert PLANNED == ["authenticate_api_key"]  # noqa: F405


def test_errors_share_one_base():
    for exc in (NotAuthenticated, NotAllowed, InvitationRejected, InvalidInput, AccountConflict, SeedRefused):  # noqa: F405
        assert issubclass(exc, IdentityError)  # noqa: F405


def test_session_grant_and_issued_invitation_models():
    grant = SessionGrant(token="t", user=_user(["finance"]), expires_at=FUTURE)  # noqa: F405
    assert grant.user.roles == ["finance"] and grant.expires_at == FUTURE
    with pytest.raises(ValidationError):
        SessionGrant(token="t", user=_user(["finance"]), expires_at=datetime(2030, 1, 1))  # noqa: F405
    issued = IssuedInvitation(invitation=_invitation(["finance"]), token="t", link="http://x.test/i#t")  # noqa: F405
    assert issued.link.endswith("#t")
    with pytest.raises(ValidationError):
        IssuedInvitation(invitation=_invitation(["finance"]), token="t")  # noqa: F405


def _settings(**kw):
    return IdentitySettings(_env_file=None, **kw)


@pytest.mark.parametrize("field,bad,good", [
    ("session_ttl_hours", (0, 169), (1, 168)),
    ("invite_ttl_hours", (0, 721), (1, 720)),
])
def test_ttl_settings_bounds(field, bad, good):
    for v in bad:
        with pytest.raises(ValidationError):
            _settings(**{field: v})
    for v in good:
        assert getattr(_settings(**{field: v}), field) == v


def test_settings_defaults():
    s = _settings()
    assert (s.session_ttl_hours, s.invite_ttl_hours, s.cookie_secure) == (12, 72, True)
    assert s.superadmin_email == "" and s.superadmin_password.get_secret_value() == ""
    assert "not-a-real" not in repr(_settings(superadmin_password="not-a-real-password"))


def test_superadmin_configured_needs_both_values():
    assert _settings(superadmin_email="r@example.test", superadmin_password="not-a-real-password").superadmin_configured
    assert not _settings(superadmin_email="r@example.test").superadmin_configured
    assert not _settings(superadmin_password="not-a-real-password").superadmin_configured
    assert not _settings(superadmin_email="  ", superadmin_password="not-a-real-password").superadmin_configured
    assert not _settings(superadmin_email="r@example.test", superadmin_password="   ").superadmin_configured


def test_sign_in_models():
    event = SignInEvent(id="e", at=FUTURE, user_id=None, email=None, outcome="unknown_account")  # noqa: F405
    assert event.account_locked is False
    with pytest.raises(ValidationError):
        SignInEvent(id="e", at=FUTURE, user_id=None, email=None, outcome="bogus")  # noqa: F405
    with pytest.raises(ValidationError):
        SignInEvent(id="e", at=datetime(2030, 1, 1), user_id=None, email=None, outcome="signed_in")  # noqa: F405
    assert ChallengeGrant(token="t", step="enrol", user_id="u", expires_at=FUTURE).step == "enrol"  # noqa: F405
    with pytest.raises(ValidationError):
        ChallengeGrant(token="t", step="sms", user_id="u", expires_at=FUTURE)  # noqa: F405
    issued = IssuedInvitation(invitation=_invitation(["finance"]), token="t", link="http://x.test/i#t")  # noqa: F405
    assert issued.delivery == "not_configured"
    with pytest.raises(ValidationError):
        IssuedInvitation(invitation=_invitation(["finance"]), token="t", link="l", delivery="queued")  # noqa: F405
    assert Enrolment(secret="S", otpauth_uri="otpauth://totp/x", account="a", issuer="AFI").issuer == "AFI"  # noqa: F405


def test_new_functions_are_exposed():
    for fn in ("verify_code", "enrolment", "confirm_enrolment", "reset_authenticator", "list_sign_ins"):
        assert callable(getattr(contract, fn))
    assert issubclass(AuthenticatorUnavailable, IdentityError)  # noqa: F405
    assert (CHALLENGE_COOKIE, TOTP_DIGITS, TOTP_PERIOD_SECONDS) == ("afi_challenge", 6, 30)  # noqa: F405
    assert (TOTP_DRIFT_STEPS, TOTP_ISSUER) == (1, "AFI")  # noqa: F405
    assert (MAX_SIGN_IN_LOG_LIMIT, MAX_CODE_INPUT_LENGTH) == (500, 256)  # noqa: F405


def test_lockout_constant_is_five():
    assert MAX_FAILED_SIGN_INS == 5  # noqa: F405
