"""Process runner shared by the platform process (parent) and the OCR worker: environment, tool paths,
start, group kill, bounded file read, kernel limits. No logging, no Pillow, no shell.

Errors are raised outside any `except` block (a flag is set inside it) so none carries a `__context__`.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Callable, Literal

from modules.ocr.contract import OcrEngineFailed, OcrLimits, OcrTimeout, TimeoutStep

ToolName = Literal["tesseract", "pdfinfo", "pdftoppm"]
TOOL_NAMES: tuple[ToolName, ...] = ("tesseract", "pdfinfo", "pdftoppm")

_POLL_S = 0.02


def child_env(workdir: Path) -> dict[str, str]:
    """Exactly five variables: no proxy, no TESSDATA_PREFIX, no PYTHON*; HOME and TMPDIR are the private directory."""
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LC_ALL": "C.UTF-8",
        "OMP_THREAD_LIMIT": "1",
        "HOME": str(workdir),
        "TMPDIR": str(workdir),
    }


def resolve_tools(resolve: Callable[[str], str | None] = shutil.which) -> dict[ToolName, str | None]:
    """Absolute path of each tool, or None when missing; the caller decides what a missing tool means."""
    found: dict[ToolName, str | None] = {}
    for name in TOOL_NAMES:
        path = resolve(name)
        found[name] = os.path.abspath(path) if path else None
    return found


def start(argv: list[str], *, cwd: Path, stdout_path: Path | None, new_group: bool) -> subprocess.Popen:
    """Start a local process: no shell, no stdin, stderr discarded, stdout to a file or discarded."""
    if stdout_path is None:
        return subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=cwd,
            env=child_env(cwd),
            start_new_session=new_group,
            close_fds=True,
        )
    with open(stdout_path, "wb") as out:
        return subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.DEVNULL,
            cwd=cwd,
            env=child_env(cwd),
            start_new_session=new_group,
            close_fds=True,
        )


def _exited(pid: int) -> bool:
    """True when the child has exited, without reaping it (the unreaped leader keeps its group id)."""
    try:
        return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:
        return True


def finish_group(proc: subprocess.Popen, timeout_s: float, *, grace_s: float) -> tuple[int | None, bool]:
    """Wait for the worker without reaping it, kill its whole group on every exit path, reap with a time bound.
    Returns (returncode, timed_out); raises nothing, the caller picks the error."""
    timed_out = False
    try:
        end = time.monotonic() + timeout_s
        while not _exited(proc.pid):
            if time.monotonic() >= end:
                timed_out = True
                break
            time.sleep(min(_POLL_S, max(0.0, end - time.monotonic())))
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    returncode: int | None
    try:
        returncode = proc.wait(timeout=grace_s)
    except subprocess.TimeoutExpired:
        returncode = None
    return returncode, timed_out


def run_tool(
    path: str,
    args: list[str],
    *,
    cwd: Path,
    timeout_s: float,
    step: TimeoutStep,
    page: int | None = None,
    stdout_path: Path | None = None,
) -> int:
    """Worker side: run one tool in the worker's own group (the parent's group kill reaches it)."""
    if timeout_s <= 0:
        raise OcrTimeout("deadline", page)
    proc = start([path, *args], cwd=cwd, stdout_path=stdout_path, new_group=False)
    expired = False
    try:
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            expired = True
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if expired:
        raise OcrTimeout(step, page)
    return proc.returncode


def read_capped(path: Path, cap: int) -> bytes:
    """Stat first, refuse above the cap, then read at most cap + 1 bytes. A missing file raises FileNotFoundError."""
    if path.stat().st_size > cap:
        raise OcrEngineFailed("unreadable_output")
    with open(path, "rb") as handle:
        data = handle.read(cap + 1)
    if len(data) > cap:
        raise OcrEngineFailed("unreadable_output")
    return data


def apply_limits(limits: OcrLimits) -> None:
    """Kernel limits on the calling process, inherited by every process it starts. `resource` is imported here, not
    at module level, so the API loads on a developer's Windows machine; on a system without it this raises, so the OCR
    worker never runs without its limits."""
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (limits.worker_memory_bytes, limits.worker_memory_bytes))
    resource.setrlimit(resource.RLIMIT_FSIZE, (limits.worker_file_bytes, limits.worker_file_bytes))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (limits.worker_open_files, limits.worker_open_files))
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
