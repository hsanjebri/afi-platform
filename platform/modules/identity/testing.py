"""Test support for identity: memory store, accounts and signed-in clients. Imported by tests only."""
import base64
import secrets
import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from modules.identity import contract, passwords, secretbox, service, totp
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import SESSION_COOKIE, IntegratorPolicy, IssuedApiKey, Role, User
from modules.identity.repository import UserRecord
from modules.identity.settings import get_identity_settings

DEFAULT_PASSWORD = "correct-horse-battery"  # fake test value


def use_memory_identity(monkeypatch) -> MemoryRepository:
    repo = MemoryRepository()
    monkeypatch.setattr(service, "repository", lambda: repo)
    monkeypatch.setattr(service, "mailer", lambda: None)
    monkeypatch.setenv("IDENTITY_TOTP_KEY", base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"))
    get_identity_settings.cache_clear()
    return repo


def add_account(
    repo: MemoryRepository, roles: list[Role], *, email: str | None = None, password: str | None = None,
    active: bool = True,
) -> tuple[User, str]:
    password = password or DEFAULT_PASSWORD
    uid = uuid.uuid4().hex
    user = User(id=uid, display_name="Test User", email=email or f"{uid[:8]}@example.test", roles=list(roles), active=active)
    repo.add_user(UserRecord(user=user, password_hash=passwords.hash_password(password), created_at=datetime.now(UTC)))
    return user, password


def enrol_super_admin(repo: MemoryRepository, user: User, *, now: datetime | None = None) -> bytes:
    """Give the account an enrolled authenticator through the repository; returns the raw secret."""
    key = get_identity_settings().totp_key_bytes
    assert key is not None, "use_memory_identity sets the key"
    secret = totp.new_secret()
    rec = repo.get_user(user.id)
    repo._users[user.id] = rec.model_copy(update={
        "totp_secret": secretbox.encrypt(key, secret, aad=b"identity.totp:" + user.id.encode("utf-8")),
        "totp_enrolled_at": now or datetime.now(UTC),
    })
    return secret


def current_code(secret: bytes, now: datetime | None = None) -> str:
    return totp.hotp(secret, totp.step_of(now or datetime.now(UTC)))


def sign_in(client: TestClient, email: str, password: str) -> None:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.status_code


def sign_in_super_admin(client: TestClient, email: str, password: str, secret: bytes) -> None:
    """Drive the HTTP flow: password, then the current code (an enrolled account) over the challenge cookie."""
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 202, response.status_code
    assert response.json()["step"] == "code"
    response = client.post("/auth/login/code", json={"code": current_code(secret)})
    assert response.status_code == 200, response.status_code


def signed_in_client(app, monkeypatch, roles: list[Role]) -> tuple[TestClient, User]:
    """A client holding a live session for a new user with these roles. Needs no router and no guard."""
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, roles)
    if "super_admin" in roles:
        secret = enrol_super_admin(repo, user)
        challenge = contract.login(user.email, password)
        grant = contract.verify_code(challenge.token, current_code(secret))
    else:
        grant = contract.login(user.email, password)
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, grant.token)
    return client, user


def issue_integrator_key(repo: MemoryRepository, *, name: str = "Integrator",
                         policy: IntegratorPolicy | None = None,
                         issued_by: str = "admin") -> IssuedApiKey:
    """Issue one key in a test store; the audit goes to the suite's in-memory trail."""
    return contract.issue_api_key(name, policy or IntegratorPolicy(domains=["integrator.example"]),
                                  issued_by=issued_by, repo=repo)
