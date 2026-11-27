"""App tests never seed the configured database from a developer's .env: the super-admin settings start empty."""
import pytest

from modules.identity.settings import get_identity_settings


@pytest.fixture(autouse=True)
def _no_identity_seed(monkeypatch):
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "")
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", "")
    get_identity_settings.cache_clear()
    yield
    get_identity_settings.cache_clear()
