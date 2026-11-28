"""Stand-ins for Tesseract, pdfinfo and pdftoppm, and for the OCR worker (stdlib only).

Each `fake_*` writes an executable script whose shebang is the absolute `sys.executable` and returns a
`resolve(name) -> path | None` function (the shape `runner.resolve_tools` takes); `combine` merges several.
Scripts go to `directory` or to a temporary directory removed at interpreter exit.
`record` is a file: every run appends one JSON line `{"argv": [...], "pid": n}`.
Everything here is invented: no real scan, no real text.
"""
from __future__ import annotations

import atexit
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from typing import Callable

_PRELUDE = '''\
import json, os, sys, tempfile, time
RECORD = {record!r}
if RECORD:
    with open(RECORD, "a") as _f:
        _f.write(json.dumps({{"argv": sys.argv, "pid": os.getpid()}}) + "\\n")
'''


def _directory(directory: Path | None) -> Path:
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)
        return directory
    path = Path(tempfile.mkdtemp(prefix="afi-fake-tools-"))
    atexit.register(shutil.rmtree, path, ignore_errors=True)
    return path


def _script(directory: Path | None, name: str, body: str) -> Path:
    path = _directory(directory) / name
    path.write_text(f"#!{os.path.abspath(sys.executable)}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IRUSR)
    return path


def _resolver(name: str, path: Path) -> Callable[[str], str | None]:
    def resolve(wanted: str) -> str | None:
        return str(path) if wanted == name else None

    return resolve


def combine(*resolvers: Callable[[str], str | None]) -> Callable[[str], str | None]:
    def resolve(wanted: str) -> str | None:
        for one in resolvers:
            found = one(wanted)
            if found:
                return found
        return None

    return resolve


def fake_tesseract(
    txt: str,
    tsv: str,
    *,
    stdout: bytes = b"",
    stderr: bytes = b"",
    exit_code: int = 0,
    sleep_s: float = 0.0,
    probe_sleep_s: float = 0.0,
    version: str = "tesseract 5.3.0",
    langs: tuple[str, ...] = ("ara", "fra", "eng"),
    write_bytes: int = 0,
    record: Path | None = None,
    directory: Path | None = None,
) -> Callable[[str], str | None]:
    """Answers `--version` and `--list-langs`; otherwise `<image> <outbase> ...` writes `<outbase>.txt` and
    `<outbase>.tsv`, writes `write_bytes` more to `<outbase>.extra`, calls `tempfile.mkstemp()`."""
    body = _PRELUDE.format(record=str(record) if record else "") + f'''
args = sys.argv[1:]
if args[:1] == ["--version"]:
    time.sleep({probe_sleep_s!r})
    sys.stdout.write({version!r} + "\\n")
    sys.exit(0)
if args[:1] == ["--list-langs"]:
    time.sleep({probe_sleep_s!r})
    sys.stdout.write("List of available languages (" + str(len({langs!r})) + "):\\n")
    for _l in {tuple(langs)!r}:
        sys.stdout.write(_l + "\\n")
    sys.exit(0)
_fd, _tmp = tempfile.mkstemp()
os.close(_fd)
sys.stdout.buffer.write({stdout!r})
sys.stdout.buffer.flush()
sys.stderr.buffer.write({stderr!r})
sys.stderr.buffer.flush()
time.sleep({sleep_s!r})
_base = args[1]
with open(_base + ".txt", "w", encoding="utf-8") as _f:
    _f.write({txt!r})
with open(_base + ".tsv", "w", encoding="utf-8") as _f:
    _f.write({tsv!r})
if {write_bytes!r}:
    with open(_base + ".extra", "wb") as _f:
        _f.write(b"x" * {write_bytes!r})
sys.exit({exit_code!r})
'''
    return _resolver("tesseract", _script(directory, "tesseract", body))


def fake_pdfinfo(
    pages: int,
    *,
    exit_code: int = 0,
    sleep_s: float = 0.0,
    record: Path | None = None,
    directory: Path | None = None,
) -> Callable[[str], str | None]:
    body = _PRELUDE.format(record=str(record) if record else "") + f'''
time.sleep({sleep_s!r})
sys.stdout.write("Pages:          " + str({pages!r}) + "\\n")
sys.exit({exit_code!r})
'''
    return _resolver("pdfinfo", _script(directory, "pdfinfo", body))


def fake_pdftoppm(
    png_bytes: bytes,
    *,
    sleep_s: float = 0.0,
    record: Path | None = None,
    directory: Path | None = None,
) -> Callable[[str], str | None]:
    """Reads `-f N` and the last argument (the output prefix) and writes `<prefix>-<N>.png` (no zero padding)."""
    body = _PRELUDE.format(record=str(record) if record else "") + f'''
time.sleep({sleep_s!r})
_args = sys.argv[1:]
_first = _args[_args.index("-f") + 1] if "-f" in _args else "1"
with open(_args[-1] + "-" + _first + ".png", "wb") as _f:
    _f.write({png_bytes!r})
sys.exit(0)
'''
    return _resolver("pdftoppm", _script(directory, "pdftoppm", body))


def fake_worker(script_body: str, *, directory: Path | None = None) -> Path:
    """An executable stand-in for the worker command: `script_body` is Python source, run as `<path> <workdir>`
    (`sys.argv[1]` is the work directory). Returns the script path."""
    return _script(directory, "worker", script_body)
