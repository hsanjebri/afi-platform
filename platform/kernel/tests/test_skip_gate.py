"""The gate is proved by real inner pytest sessions: each case would pass vacuously if the hooks were missing."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import kernel
from kernel.pytest_skip_gate import ALLOWED_KEYWORDS, ENV, unexpected_skips

PLATFORM = Path(kernel.__file__).parents[1]

PASSING = "def test_ok():\n    assert True\n"
PLAIN_SKIP = "import pytest\n\ndef test_skipped():\n    pytest.skip('plain reason')\n"
MODULE_SKIP = "import pytest\n\npytest.skip('module reason', allow_module_level=True)\n"
AFI_SKIP = (
    "import pytest\n\n@pytest.mark.afi_data\ndef test_real_only():\n    pytest.skip('AFI data absent')\n"
)
DALILA_SKIP = (
    "import pytest\n\n@pytest.mark.dalila_dump\ndef test_dump_only():\n    pytest.skip('Dalila dump absent')\n"
)
OTHER_MARKER_SKIP = (
    "import pytest\n\n@pytest.mark.integration\ndef test_other():\n    pytest.skip('other reason')\n"
)

def _marked_skip(marker: str) -> str:
    return f"import pytest\n\n@pytest.mark.{marker}\ndef test_marked():\n    pytest.skip('marked reason')\n"


FAILING = "def test_bad():\n    assert False\n"


def run_session(tmp_path: Path, files: dict[str, str], value: str | None):
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    afi_data: real data only\n    dalila_dump: dump only\n    integration: other\n")
    for name, body in files.items():
        (tmp_path / name).write_text(textwrap.dedent(body))
    env = {k: v for k, v in os.environ.items() if k != ENV}
    env["PYTHONPATH"] = str(PLATFORM)
    if value is not None:
        env[ENV] = value
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "kernel.pytest_skip_gate", "-p", "no:cacheprovider",
         "-q", "-rs", *files],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )


def test_gate_fails_on_an_unmarked_skip(tmp_path):
    result = run_session(tmp_path, {"test_a.py": PASSING, "test_b.py": PLAIN_SKIP}, "1")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "test_b.py::test_skipped: plain reason" in result.stdout


def test_gate_fails_on_a_collection_skip(tmp_path):
    result = run_session(tmp_path, {"test_a.py": PASSING, "test_mod.py": MODULE_SKIP}, "1")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "test_mod.py: module reason" in result.stdout


def test_gate_allows_afi_data_skips(tmp_path):
    result = run_session(tmp_path, {"test_a.py": PASSING, "test_b.py": AFI_SKIP}, "1")
    assert result.returncode == 0, result.stdout + result.stderr


def test_gate_is_off_without_the_variable(tmp_path):
    files = {"test_a.py": PASSING, "test_b.py": PLAIN_SKIP}
    assert run_session(tmp_path, files, None).returncode == 0
    assert run_session(tmp_path, files, "0").returncode == 0


def test_gate_keeps_a_failure_failing(tmp_path):
    result = run_session(tmp_path, {"test_a.py": FAILING, "test_b.py": PLAIN_SKIP}, "1")
    assert result.returncode == 1, result.stdout + result.stderr


def test_gate_allows_dalila_dump_skips(tmp_path):
    result = run_session(tmp_path, {"test_a.py": PASSING, "test_b.py": DALILA_SKIP}, "1")
    assert result.returncode == 0, result.stdout + result.stderr


def test_gate_still_rejects_other_markers(tmp_path):
    result = run_session(tmp_path, {"test_a.py": PASSING, "test_b.py": OTHER_MARKER_SKIP}, "1")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "test_b.py::test_other: other reason" in result.stdout
    assert "afi_data / dalila_dump" in result.stdout


def test_unexpected_skips_accepts_a_single_keyword_string():
    records = [("a.py::x", "r", {"afi_data"}), ("b.py::y", "r", {"dalila_dump"}), ("c.py::z", "r", {"integration"})]
    assert unexpected_skips(records, "afi_data") == [("b.py::y", "r"), ("c.py::z", "r")]
    assert unexpected_skips(records) == [("c.py::z", "r")]
    assert unexpected_skips(records, ["afi_data", "dalila_dump"]) == [("c.py::z", "r")]
    assert unexpected_skips([("d.py::w", "r", {"afi_dat"})], "afi_data") == [("d.py::w", "r")]


def test_exactly_two_markers_are_allowed():
    assert ALLOWED_KEYWORDS == ("afi_data", "dalila_dump")


@pytest.mark.parametrize("marker", ["redis", "afi_data_x", "dalila"])
def test_gate_refuses_look_alike_markers(tmp_path, marker):
    result = run_session(tmp_path, {"test_a.py": PASSING, "test_b.py": _marked_skip(marker)}, "1")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "test_b.py::test_marked: marked reason" in result.stdout
