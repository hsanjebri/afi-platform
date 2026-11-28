"""Process runner and worker protocol: real Python subprocesses and process groups, no system package."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

import pytest

from modules.ocr import protocol, runner
from modules.ocr.contract import OcrEngineFailed, OcrLimits, OcrTimeout
from modules.ocr.tests import fake_tools

PLATFORM_DIR = Path(__file__).resolve().parents[3]
MARKER = "MARKER-FICTITIOUS-7Q2X"
SLEEPER = "import time; time.sleep(30)"


def _alive(pid: int) -> bool:
    """Running means a /proc entry whose state is not Z."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return text.rsplit(")", 1)[1].split()[0] != "Z"


def _wait_for(path: Path, timeout: float = 10.0) -> str:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.exists() and path.read_text().strip():
            return path.read_text()
        time.sleep(0.02)
    raise AssertionError(f"{path.name} never appeared")


def _gone(*pids: int, timeout: float = 3.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not any(_alive(p) for p in pids):
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def groups():
    """Every process group started by a test is killed at the end, even when the test fails."""
    started: list[subprocess.Popen] = []
    yield started
    for proc in started:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)


def _script(tmp_path: Path, name: str, body: str) -> list[str]:
    path = tmp_path / name
    path.write_text(body)
    return [sys.executable, "-I", "-B", str(path)]


GRANDCHILD_SCRIPT = f"""
import subprocess, sys
g = subprocess.Popen([sys.executable, "-c", {SLEEPER!r}])
open("grandchild.pid", "w").write(str(g.pid))
{{tail}}
"""


def test_finish_group_kills_the_group_on_timeout(tmp_path, groups):
    argv = _script(tmp_path, "child.py", GRANDCHILD_SCRIPT.format(tail="import time; time.sleep(30)"))
    proc = runner.start(argv, cwd=tmp_path, stdout_path=None, new_group=True)
    groups.append(proc)
    grandchild = int(_wait_for(tmp_path / "grandchild.pid"))
    began = time.monotonic()
    returncode, timed_out = runner.finish_group(proc, 0.5, grace_s=2)
    assert time.monotonic() - began < 2.0
    assert timed_out is True
    assert returncode == -signal.SIGKILL
    assert _gone(proc.pid, grandchild)


def test_finish_group_kills_leftovers_after_a_normal_exit(tmp_path, groups):
    argv = _script(tmp_path, "child.py", GRANDCHILD_SCRIPT.format(tail="sys.exit(1)"))
    proc = runner.start(argv, cwd=tmp_path, stdout_path=None, new_group=True)
    groups.append(proc)
    grandchild = int(_wait_for(tmp_path / "grandchild.pid"))
    assert runner.finish_group(proc, 10, grace_s=2) == (1, False)
    assert _gone(grandchild)


def test_reap_is_bounded(tmp_path, groups, monkeypatch):
    argv = _script(tmp_path, "child.py", "import time; time.sleep(30)")
    proc = runner.start(argv, cwd=tmp_path, stdout_path=None, new_group=True)
    groups.append(proc)
    real_wait = proc.wait

    def blocked(timeout=None):
        time.sleep(timeout)  # a process stuck in the kernel: only the bound ends the wait
        raise subprocess.TimeoutExpired("child", timeout)

    monkeypatch.setattr(proc, "wait", blocked)
    began = time.monotonic()
    returncode, timed_out = runner.finish_group(proc, 0.1, grace_s=0.5)
    assert time.monotonic() - began < 0.5 + 0.5 + 0.1
    assert (returncode, timed_out) == (None, True)
    monkeypatch.setattr(proc, "wait", real_wait)


def test_run_tool_timeout_has_no_context(tmp_path):
    sleeper = fake_tools.fake_worker(f"{SLEEPER}\n", directory=tmp_path / "bin")
    with pytest.raises(OcrTimeout) as caught:
        runner.run_tool(str(sleeper), [], cwd=tmp_path, timeout_s=0.3, step="tesseract", page=2)
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert caught.value.args == ("tesseract", 2)


def test_run_tool_returns_the_exit_code(tmp_path):
    script = fake_tools.fake_worker("import sys; sys.exit(3)\n", directory=tmp_path / "bin")
    assert runner.run_tool(str(script), [], cwd=tmp_path, timeout_s=10, step="pdfinfo") == 3


def test_no_time_left_starts_nothing(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Popen must not be called")

    monkeypatch.setattr(runner.subprocess, "Popen", forbidden)
    with pytest.raises(OcrTimeout) as caught:
        runner.run_tool("/bin/true", [], cwd=tmp_path, timeout_s=0, step="tesseract", page=1)
    assert caught.value.args == ("deadline", 1)


def test_resolve_tools_maps_missing_to_none():
    found = runner.resolve_tools(lambda name: "/opt/x/" + name if name != "pdfinfo" else None)
    assert found == {"tesseract": "/opt/x/tesseract", "pdfinfo": None, "pdftoppm": "/opt/x/pdftoppm"}


def test_child_environment_is_exactly_five_keys(tmp_path, monkeypatch, groups):
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "TESSDATA_PREFIX", "PYTHONPATH"):
        monkeypatch.setenv(key, "set-in-the-parent")
    argv = _script(tmp_path, "env.py", "import json, os; json.dump(dict(os.environ), open('env.json', 'w'))")
    proc = runner.start(argv, cwd=tmp_path, stdout_path=None, new_group=True)
    groups.append(proc)
    assert proc.wait(timeout=10) == 0
    env = json.loads((tmp_path / "env.json").read_text())
    assert env == {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LC_ALL": "C.UTF-8",
        "OMP_THREAD_LIMIT": "1",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
    }
    assert runner.child_env(tmp_path) == env


def test_stdout_goes_to_a_file_and_stderr_nowhere(tmp_path, capfd, groups):
    argv = _script(
        tmp_path, "out.py", "import sys; print('to-stdout'); sys.stderr.write('to-stderr'); sys.stderr.flush()"
    )
    out = tmp_path / "out.txt"
    proc = runner.start(argv, cwd=tmp_path, stdout_path=out, new_group=False)
    groups.append(proc)
    assert proc.wait(timeout=10) == 0
    assert out.read_text() == "to-stdout\n"
    captured = capfd.readouterr()
    assert captured.out == "" and captured.err == ""


def test_read_capped_refuses_and_never_reads_past_the_cap(tmp_path, monkeypatch):
    cap = 64 * 1024
    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * 1024 * 1024)
    exact = tmp_path / "exact.bin"
    exact.write_bytes(b"y" * cap)
    sizes: list[int | None] = []
    real_open = open

    class Spy:
        def __init__(self, handle):
            self._handle = handle

        def read(self, size=-1):
            sizes.append(size)
            return self._handle.read(size)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._handle.close()

    monkeypatch.setattr(runner, "open", lambda *a, **k: Spy(real_open(*a, **k)), raising=False)
    with pytest.raises(OcrEngineFailed) as caught:
        runner.read_capped(big, cap)
    assert caught.value.args == ("unreadable_output", None)
    assert runner.read_capped(exact, cap) == b"y" * cap
    assert sizes and all(s is not None and 0 <= s <= cap + 1 for s in sizes)
    with pytest.raises(FileNotFoundError):
        runner.read_capped(tmp_path / "missing", cap)


def test_limits_are_applied_and_inherited(tmp_path, groups):
    limits = OcrLimits(worker_memory_bytes=1024**3, worker_file_bytes=1024**2, worker_open_files=32)
    body = f"""
import resource, subprocess, sys
sys.path.insert(0, {str(PLATFORM_DIR)!r})
from modules.ocr.contract import OcrLimits
from modules.ocr.runner import apply_limits
apply_limits(OcrLimits(worker_memory_bytes={limits.worker_memory_bytes}, worker_file_bytes={limits.worker_file_bytes}, worker_open_files={limits.worker_open_files}))
code = "import resource, json; print(json.dumps([resource.getrlimit(r) for r in (resource.RLIMIT_AS, resource.RLIMIT_FSIZE, resource.RLIMIT_CORE, resource.RLIMIT_NOFILE)]))"
import signal
open("sigxfsz", "w").write(str(int(signal.getsignal(signal.SIGXFSZ) == signal.SIG_DFL)))
with open("limits.json", "w") as out:
    subprocess.run([sys.executable, "-I", "-c", code], stdout=out, check=True)
"""
    proc = runner.start(_script(tmp_path, "limits.py", body), cwd=tmp_path, stdout_path=None, new_group=True)
    groups.append(proc)
    assert proc.wait(timeout=30) == 0
    seen = json.loads((tmp_path / "limits.json").read_text())
    assert seen == [
        [limits.worker_memory_bytes] * 2,
        [limits.worker_file_bytes] * 2,
        [0, 0],
        [limits.worker_open_files] * 2,
    ]
    assert (tmp_path / "sigxfsz").read_text() == "1"


def _result() -> protocol.WorkerResult:
    page = protocol.WorkerPage(
        number=1, text="texte fictif", confidence=71.5, word_count=2, script="latin",
        empty=False, truncated=False, needs_review=False,
    )
    return protocol.WorkerResult(engine_version="tesseract 5.3.0", pages=[page], confidence=71.5, needs_review=False)


def _expect_unreadable(workdir: Path, cap: int = 10_000) -> None:
    with pytest.raises(OcrEngineFailed) as caught:
        protocol.read_answer(workdir, cap)
    exc = caught.value
    assert exc.args == ("unreadable_output", None)
    assert exc.__context__ is None and exc.__cause__ is None
    assert MARKER not in "".join(traceback.format_exception(exc))


def test_answer_protocol(tmp_path):
    cases = tmp_path
    # a valid result: the document measures are read back
    ok = cases / "ok"
    ok.mkdir()
    protocol.write_json(ok / protocol.RESULT_FILE, _result())
    answer = protocol.read_answer(ok, 10_000)
    assert isinstance(answer, protocol.WorkerResult)
    assert (answer.engine_version, answer.confidence, answer.needs_review) == ("tesseract 5.3.0", 71.5, False)
    assert answer.pages[0].text == "texte fictif" and answer.pages[0].script == "latin"

    # a valid error, preferred over a result
    err = cases / "err"
    err.mkdir()
    protocol.write_json(err / protocol.RESULT_FILE, _result())
    protocol.write_json(err / protocol.ERROR_FILE, protocol.WorkerError(kind="rejected", reason="malformed", page=3))
    answer = protocol.read_answer(err, 10_000)
    assert answer == protocol.WorkerError(kind="rejected", reason="malformed", page=3)

    # every failure is unreadable_output with no chain
    bad = {
        "unknown_reason": (protocol.ERROR_FILE, json.dumps({"kind": "failed", "reason": "nope", "page": None}).encode()),
        "reason_of_another_kind": (protocol.ERROR_FILE, json.dumps({"kind": "timeout", "reason": "empty"}).encode()),
        "oversized": (protocol.RESULT_FILE, b" " * 10_001),
        "malformed_json": (protocol.RESULT_FILE, b'{"engine_version": ' + MARKER.encode()),
        "invalid_utf8": (protocol.RESULT_FILE, b"\xff\xfe" + MARKER.encode()),
        "wrong_shape": (protocol.RESULT_FILE, json.dumps([MARKER]).encode()),
        "invalid_values": (protocol.RESULT_FILE, json.dumps(
            {"engine_version": MARKER, "pages": [], "confidence": 500, "needs_review": MARKER}).encode()),
    }
    for name, (filename, data) in bad.items():
        directory = cases / name
        directory.mkdir()
        (directory / filename).write_bytes(data)
        _expect_unreadable(directory)
    neither = cases / "neither"
    neither.mkdir()
    _expect_unreadable(neither)


def test_to_exception_maps_every_kind():
    from modules.ocr.contract import OcrEngineUnavailable, ScanRejected

    assert isinstance(protocol.to_exception(protocol.WorkerError(kind="rejected", reason="empty")), ScanRejected)
    timeout = protocol.to_exception(protocol.WorkerError(kind="timeout", reason="pdftoppm", page=4))
    assert isinstance(timeout, OcrTimeout) and timeout.args == ("pdftoppm", 4)
    unavailable = protocol.to_exception(protocol.WorkerError(kind="unavailable", reason="tool_missing"))
    assert isinstance(unavailable, OcrEngineUnavailable) and unavailable.args == ("tool_missing",)
    failed = protocol.to_exception(protocol.WorkerError(kind="failed", reason="tool_failed", page=2))
    assert isinstance(failed, OcrEngineFailed) and failed.args == ("tool_failed", 2)


def test_worker_error_validation_hides_the_input():
    with pytest.raises(Exception) as caught:
        protocol.WorkerError(kind="failed", reason=MARKER)
    assert MARKER not in str(caught.value) and MARKER not in repr(caught.value)
