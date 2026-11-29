"""Every SMTP_* name is documented in .env.example and in the README settings table."""
import re

from kernel.config import REPO_ROOT
from kernel.mail import ENV_NAMES


def test_every_smtp_setting_is_documented():
    env_example_file = REPO_ROOT / ".env.example"
    readme_file = REPO_ROOT / "README.md"
    if (REPO_ROOT / ".git").exists():
        # in the repository a renamed or deleted file must fail, not pass vacuously
        assert env_example_file.is_file()
        assert readme_file.is_file()
    if not (env_example_file.is_file() and readme_file.is_file()):
        # the platform image does not ship the repository's documentation: nothing to check there
        return
    env_example = env_example_file.read_text(encoding="utf-8")
    readme = readme_file.read_text(encoding="utf-8")
    for name in ENV_NAMES:
        assert re.search(rf"^{name}=", env_example, re.MULTILINE), f"{name} missing from .env.example"
        assert f"`{name}`" in readme, f"{name} missing from the README settings table"


def test_smtp_secret_and_address_lines_in_env_example_are_empty():
    env_example_file = REPO_ROOT / ".env.example"
    if not env_example_file.is_file():
        # the platform image does not ship the repository's template: nothing to check there
        return
    env_example = env_example_file.read_text(encoding="utf-8")
    for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
        match = re.search(rf"^{name}=(.*)$", env_example, re.MULTILINE)
        assert match is not None, f"{name} missing from .env.example"
        assert match.group(1).strip() == ""
