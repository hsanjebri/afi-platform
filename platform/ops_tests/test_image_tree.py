"""Rebuilds the platform image's file layout without Docker, then runs the demo tests inside it.

The image is built from the root `.dockerignore` allowlist, so tests that read a repository file the
allowlist does not admit (for example `.gitignore`) fail there while passing in a checkout.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SCRIPT = """
import sys
from pathlib import Path
import kernel.config
if kernel.config.REPO_ROOT.resolve() != Path(sys.argv[1]).resolve():
    print("REPO_ROOT resolves to", kernel.config.REPO_ROOT, "instead of", sys.argv[1])
    sys.exit(3)
import pytest
sys.exit(pytest.main(["-p", "no:cacheprovider", "-rs", "-m", "not afi_data",
                      "modules/proc_importers/tests/test_demo.py"]))
"""


def admitted_paths() -> list[str]:
    lines = (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return [ln[1:].strip() for ln in lines if ln.startswith("!") and not ln.startswith("#")]


def test_demo_tests_pass_without_repository_files(tmp_path):
    admitted = admitted_paths()
    assert "platform/modules" in admitted and "platform/kernel" in admitted
    ignore = shutil.ignore_patterns("__pycache__", "*.egg-info", ".pytest_cache")
    for rel in admitted:
        src, dst = REPO / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=ignore)
        else:
            shutil.copy2(src, dst)
    assert not (tmp_path / ".gitignore").exists()

    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(tmp_path)], cwd=tmp_path / "platform",
        env={**os.environ, "PYTHONPATH": str(tmp_path / "platform")},
        capture_output=True, text=True, timeout=300)
    report = f"stdout:\n{done.stdout}\nstderr:\n{done.stderr}"
    assert done.returncode == 0, report
    assert "skipped" not in done.stdout, report
