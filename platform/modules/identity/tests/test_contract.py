from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from modules.identity import contract
from modules.identity.contract import *  # noqa: F403

ARGS = {
    "authenticate": ("t",),
    "authenticate_api_key": ("k",),
    "get_user": ("u1",),
    "has_role": (None, "finance"),
    "invite": ("a@example.test", ["finance"], "u1"),
    "accept_invitation": ("t", "Name", "pw"),
}
FUTURE = datetime(2030, 1, 1, tzinfo=timezone.utc)


def _user(roles):
    return User(id="u", display_name="N", email="a@example.test", roles=roles)  # noqa: F405


def _invitation(roles, expires_at=FUTURE):
    return Invitation(id="i", email="a@example.test", roles=roles, invited_by="u0", expires_at=expires_at)  # noqa: F405


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "identity" and h.status == "stub" and h.db_schema == 'identity'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


@pytest.mark.parametrize("fn", contract.PLANNED)
def test_every_planned_function_is_a_stub(fn):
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
