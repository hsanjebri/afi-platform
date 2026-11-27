"""Every IdentitySettings field is documented in .env.example and in the README settings table."""
import re

from kernel.config import REPO_ROOT
from modules.identity.settings import IdentitySettings


def _names() -> list[str]:
    return [f"IDENTITY_{field.upper()}" for field in IdentitySettings.model_fields]


def test_every_identity_setting_is_documented():
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    names = _names()
    assert len(names) == 7
    for name in names:
        assert re.search(rf"^{name}=", env_example, re.MULTILINE), f"{name} missing from .env.example"
        assert f"`{name}`" in readme, f"{name} missing from the README settings table"


def test_secret_lines_in_env_example_are_empty():
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for name in ("IDENTITY_SUPERADMIN_EMAIL", "IDENTITY_SUPERADMIN_PASSWORD"):
        match = re.search(rf"^{name}=(.*)$", env_example, re.MULTILINE)
        assert match is not None, f"{name} missing from .env.example"
        assert match.group(1).strip() == ""
