"""`rassed reset-authenticator`: the operator clears a staff account's authenticator, lockout and sessions."""
from datetime import UTC, datetime, timedelta

from app.cli import main
from modules.identity import contract as identity
from modules.identity import passwords
from modules.identity.repository import SessionRecord
from modules.identity.testing import add_account, enrol_super_admin, use_memory_identity

EMAIL = "operator-target@example.test"


def _enrolled_locked_with_session(repo):
    user, password = add_account(repo, ["super_admin"], email=EMAIL)
    enrol_super_admin(repo, user)
    now = datetime.now(UTC)
    repo.add_session(SessionRecord(token_hash=passwords.hash_token("raw-session"), user_id=user.id,
                                   created_at=now, expires_at=now + timedelta(hours=1)))
    for _ in range(identity.MAX_FAILED_SIGN_INS):
        repo.record_failed_sign_in(user.id, now=now, threshold=identity.MAX_FAILED_SIGN_INS,
                                   lock_until=now + timedelta(minutes=15))
    return user, password


def test_reset_forces_reenrolment(monkeypatch, capsys):
    repo = use_memory_identity(monkeypatch)
    user, password = _enrolled_locked_with_session(repo)
    assert repo.get_user(user.id).locked_until is not None
    assert main(["reset-authenticator", "--email", EMAIL]) == 0
    assert capsys.readouterr().out.strip() == "Code d'authentification réinitialisé."
    rec = repo.get_user(user.id)
    assert (rec.totp_secret, rec.totp_enrolled_at, rec.locked_until, rec.failed_sign_ins) == (None, None, None, 0)
    assert repo.get_session(passwords.hash_token("raw-session")) is None
    grant = identity.login(EMAIL, password)
    assert grant.step == "enrol"
    events = repo.list_sign_in_events(user_id=user.id, limit=50)
    assert "authenticator_reset" in [e.outcome for e in events]


def test_not_enrolled_account_lifts_lock(monkeypatch, capsys):
    repo = use_memory_identity(monkeypatch)
    add_account(repo, ["finance"], email=EMAIL)
    assert main(["reset-authenticator", "--email", EMAIL]) == 0
    assert capsys.readouterr().out.strip() == (
        "Aucun code d'authentification enregistré pour ce compte ; verrouillage levé.")


def test_unknown_address_exit_2(monkeypatch, capsys):
    use_memory_identity(monkeypatch)
    assert main(["reset-authenticator", "--email", "nobody@example.test"]) == 2
    out = capsys.readouterr()
    assert out.out == "" and out.err.strip() == "Compte introuvable."


def test_output_does_not_echo_address(monkeypatch, capsys):
    repo = use_memory_identity(monkeypatch)
    _enrolled_locked_with_session(repo)
    main(["reset-authenticator", "--email", EMAIL])
    main(["reset-authenticator", "--email", "Nobody@example.test"])
    out = capsys.readouterr()
    assert "example.test" not in out.out + out.err and "operator-target" not in out.out + out.err
