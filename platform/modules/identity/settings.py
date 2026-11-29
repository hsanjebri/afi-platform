"""identity settings: IDENTITY_* variables, read from the environment and the repo-root .env."""
import base64
import binascii
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT

MIN_SESSION_REF_KEY_LENGTH = 32  # characters, after stripping
TOTP_KEY_BYTES = 32


class IdentitySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IDENTITY_", env_file=REPO_ROOT / ".env", extra="ignore")

    superadmin_email: str = ""
    superadmin_password: SecretStr = SecretStr("")
    superadmin_name: str = "Super administrateur"
    session_ttl_hours: int = Field(12, ge=1, le=168)
    invite_ttl_hours: int = Field(72, ge=1, le=720)
    cookie_secure: bool = True
    invite_url: str = "http://localhost:3000/fr/invitation"
    totp_key: SecretStr = SecretStr("")
    lockout_minutes: int = Field(15, ge=1, le=1440)
    challenge_ttl_minutes: int = Field(5, ge=1, le=15)

    @property
    def superadmin_configured(self) -> bool:
        return bool(self.superadmin_email.strip()) and bool(self.superadmin_password.get_secret_value().strip())

    @property
    def totp_key_bytes(self) -> bytes | None:
        """The authenticator encryption key: urlsafe base64 (padding optional) of exactly 32 bytes, else None."""
        text = self.totp_key.get_secret_value().strip()
        if not text:
            return None
        try:
            raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        except (binascii.Error, ValueError):
            return None
        return raw if len(raw) == TOTP_KEY_BYTES else None


@lru_cache
def get_identity_settings() -> IdentitySettings:
    return IdentitySettings()


class SessionRefSettings(BaseSettings):
    """SESSION_REF_KEY (no prefix): the key of the analytics session reference. Missing or short means no reference."""
    model_config = SettingsConfigDict(env_prefix="", env_file=REPO_ROOT / ".env", extra="ignore")

    session_ref_key: SecretStr = SecretStr("")

    @property
    def key_bytes(self) -> bytes | None:
        key = self.session_ref_key.get_secret_value().strip()
        return key.encode("utf-8") if len(key) >= MIN_SESSION_REF_KEY_LENGTH else None


@lru_cache
def get_session_ref_settings() -> SessionRefSettings:
    return SessionRefSettings()
