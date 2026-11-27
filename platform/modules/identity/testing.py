"""Test support for identity: memory store, accounts and signed-in clients. Imported by tests only."""
import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from modules.identity import contract, passwords, service
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import SESSION_COOKIE, Role, User
from modules.identity.repository import UserRecord

DEFAULT_PASSWORD = "correct-horse-battery"  # fake test value


def use_memory_identity(monkeypatch) -> MemoryRepository:
    repo = MemoryRepository()
    monkeypatch.setattr(service, "repository", lambda: repo)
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


def sign_in(client: TestClient, email: str, password: str) -> None:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.status_code


def signed_in_client(app, monkeypatch, roles: list[Role]) -> tuple[TestClient, User]:
    """A client holding a live session for a new user with these roles. Needs no router and no guard."""
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, roles)
    grant = contract.login(user.email, password)
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, grant.token)
    return client, user
