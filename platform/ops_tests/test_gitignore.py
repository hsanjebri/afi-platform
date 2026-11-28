"""Repository-level ignore checks that need a git checkout. They never skip and never run in the image."""
import shutil
import subprocess
from pathlib import Path

import pytest

import app.cli

REPO = Path(__file__).resolve().parents[2]

# files written by `python -m app.cli demo-data` under its output folder
DEMO_FILES = ("clean/tenders_2026.json", "clean/plan_2026.json", "DEMO.md")


def ignore_problems(repo: Path) -> list[str]:
    out = app.cli.DEMO_DATA_OUT
    problems: list[str] = []
    for name in DEMO_FILES:
        path = f"{out.as_posix()}/{name}"
        try:
            done = subprocess.run(["git", "-C", str(repo), "check-ignore", "-v", "--no-index", "--", path],
                                  capture_output=True, text=True)
        except FileNotFoundError:
            pytest.fail("git is required for repository checks and was not found on PATH")
        if done.returncode == 128:
            pytest.fail(f"{repo} is not a git work tree or git failed: {done.stderr.strip()}")
        if done.returncode == 1:
            problems.append(f"{path} is not ignored")
            continue
        rule = done.stdout.split(":", 2)[2].split("\t", 1)[0]
        if rule.startswith("!"):
            problems.append(f"{path} decided by negation {rule}")
    return problems


@pytest.fixture
def scratch_repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    shutil.copy2(REPO / ".gitignore", tmp_path / ".gitignore")
    return tmp_path


def test_demo_output_folder_is_ignored_by_git():
    assert ignore_problems(REPO) == []


def test_check_passes_on_the_real_rules_in_a_scratch_repo(scratch_repo):
    assert ignore_problems(scratch_repo) == []


@pytest.mark.parametrize("rule", ["!/data/rassed/demo/", "!data/rassed/*", "!**/demo/"])
def test_check_rejects_reincluding_rules(scratch_repo, rule):
    with (scratch_repo / ".gitignore").open("a", encoding="utf-8") as f:
        f.write(f"\n{rule}\n")
    assert ignore_problems(scratch_repo) != []


def test_check_follows_the_cli_default(scratch_repo, monkeypatch):
    monkeypatch.setattr(app.cli, "DEMO_DATA_OUT", Path("data/rassed/public-demo"))
    assert ignore_problems(scratch_repo) != []
