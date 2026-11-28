"""Repository-level check of the watch block in .env.example. It reads a repository file, so it never runs in the image."""
import re
from pathlib import Path

import pytest

from modules.proc_watch.settings import WatchSettings

REPO = Path(__file__).resolve().parents[2]

FIELDS = ("enabled", "listing_url", "page_param", "max_pages", "run_seconds", "fetch_seconds",
          "read_seconds", "page_bytes", "stale_hours", "summary_seconds", "max_summaries", "store")


def template_problems(text: str) -> list[str]:
    problems: list[str] = []
    documented = dict(re.findall(r"^(WATCH_[A-Z_]+)=(.*)$", text, flags=re.M))
    expected = {"WATCH_" + f.upper() for f in FIELDS}
    if set(documented) != expected:
        problems.append(f"WATCH_ names differ: missing {sorted(expected - set(documented))}, "
                        f"extra {sorted(set(documented) - expected)}")
    if documented.get("WATCH_ENABLED") != "false":
        problems.append("WATCH_ENABLED must be false")
    if documented.get("WATCH_LISTING_URL") != "":
        problems.append("WATCH_LISTING_URL must be blank")
    for name in documented:  # a comment line precedes each variable
        if not re.search(r"^# .+\n" + name + "=", text, flags=re.M):
            problems.append(f"{name} has no comment line before it")
    return problems


def test_every_watch_setting_is_documented_in_env_example(monkeypatch):
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    assert template_problems(text) == []
    documented = dict(re.findall(r"^(WATCH_[A-Z_]+)=(.*)$", text, flags=re.M))
    for name, value in documented.items():  # the documented block itself is valid
        monkeypatch.setenv(name, value)
    assert WatchSettings(_env_file=None).enabled is False


@pytest.mark.parametrize("name", ["WATCH_" + f.upper() for f in FIELDS])
def test_a_removed_watch_line_is_detected(name):
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    broken = re.sub(rf"^{name}=.*\n", "", text, flags=re.M)
    assert broken != text and template_problems(broken)
