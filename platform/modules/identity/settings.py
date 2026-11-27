"""identity settings: IDENTITY_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class IdentitySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IDENTITY_", env_file=REPO_ROOT / ".env", extra="ignore")

    superadmin_email: str = ""
    superadmin_password: SecretStr = SecretStr("")
    superadmin_name: str = "Super administrateur"
    session_ttl_hours: int = Field(12, ge=1, le=168)
    invite_ttl_hours: int = Field(72, ge=1, le=720)
    cookie_secure: bool = True
    invite_url: str = "http://localhost:3000/invitation"

    @property
    def superadmin_configured(self) -> bool:
        return bool(self.superadmin_email.strip()) and bool(self.superadmin_password.get_secret_value().strip())


@lru_cache
def get_identity_settings() -> IdentitySettings:
    return IdentitySettings()
