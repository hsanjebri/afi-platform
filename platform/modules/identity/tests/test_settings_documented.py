"""Every IdentitySettings field is documented in .env.example and in the README settings table."""
import re

from kernel.config import REPO_ROOT
from modules.identity.settings import IdentitySettings


def _names() -> list[str]:
    return [f"IDENTITY_{field.upper()}" for field in IdentitySettings.model_fields]


def test_documentation_files_exist_in_the_repository():
    # guards the two tests below: in the repository a renamed or deleted file must fail, not pass vacuously
    if (REPO_ROOT / ".git").exists():
        assert (REPO_ROOT / ".env.example").is_file()
        assert (REPO_ROOT / "README.md").is_file()


def test_every_identity_setting_is_documented():
    names = _names()
    assert len(names) == 7
    env_example_file = REPO_ROOT / ".env.example"
    readme_file = REPO_ROOT / "README.md"
    if not (env_example_file.is_file() and readme_file.is_file()):
        # the platform image does not ship the repository's documentation: nothing to check there
        return
    env_example = env_example_file.read_text(encoding="utf-8")
    readme = readme_file.read_text(encoding="utf-8")
    for name in names:
        assert re.search(rf"^{name}=", env_example, re.MULTILINE), f"{name} missing from .env.example"
        assert f"`{name}`" in readme, f"{name} missing from the README settings table"


def test_secret_lines_in_env_example_are_empty():
    env_example_file = REPO_ROOT / ".env.example"
    if not env_example_file.is_file():
        # the platform image does not ship the repository's template: nothing to check there
        return
    env_example = env_example_file.read_text(encoding="utf-8")
    for name in ("IDENTITY_SUPERADMIN_EMAIL", "IDENTITY_SUPERADMIN_PASSWORD"):
        match = re.search(rf"^{name}=(.*)$", env_example, re.MULTILINE)
        assert match is not None, f"{name} missing from .env.example"
        assert match.group(1).strip() == ""
