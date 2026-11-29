"""`read_scan` and `health` end to end through the real worker process, with fake tools (no system package)."""
import json
import logging
import struct
import sys
import tempfile
import time
import zlib
from dataclasses import replace
from pathlib import Path

import pytest

from modules.ocr import service
from modules.ocr import runner
from modules.ocr.contract import (
    DEFAULT_LIMITS,
    OcrEngineFailed,
    OcrEngineUnavailable,
    OcrError,
    OcrLimits,
    OcrTimeout,
    ScanRejected,
    route_engine,
)
from modules.ocr.contract import ScanRequest
from modules.ocr.tests import fake_tools, synthetic

HEADER = "\t".join(["level", "page_num", "block_num", "par_num", "line_num", "word_num", "left", "top",
                    "width", "height", "conf", "text"])
TSV = HEADER + "\n" + "\t".join(["5", "1", "1", "1", "1", "1", "0", "0", "10", "10", "90", "bonjour"]) + "\n"
TXT = "bonjour\n"


def _limits(**changes) -> OcrLimits:
    base = dict(probe_timeout_s=5, tesseract_timeout_s=10, pdfinfo_timeout_s=5, pdftoppm_timeout_s=5)
    base.update(changes)
    return replace(DEFAULT_LIMITS, **base)


def _png() -> bytes:
    return synthetic.as_png(synthetic.blank_page())


def _pdf() -> bytes:
    return synthetic.as_pdf([synthetic.pattern_page()])


def _tools(tmp_path: Path, *, record: Path | None = None, tesseract: dict | None = None, pdfinfo_pages: int = 1,
           pdfinfo: dict | None = None, pdftoppm: dict | None = None):
    directory = tmp_path / "tools"
    return fake_tools.combine(
        fake_tools.fake_tesseract(TXT, TSV, record=record, directory=directory, **(tesseract or {})),
        fake_tools.fake_pdfinfo(pdfinfo_pages, record=record, directory=directory, **(pdfinfo or {})),
        fake_tools.fake_pdftoppm(_png(), record=record, directory=directory, **(pdftoppm or {})),
    )


def _worker(tmp_path: Path, body: str) -> list[str]:
    return [str(fake_tools.fake_worker(body, directory=tmp_path / "workers"))]


def _request(content: bytes, **kw) -> ScanRequest:
    return ScanRequest(content=content, **kw)


def _alive(pid: int) -> bool:
    """Running (not gone, not a zombie)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat.rsplit(")", 1)[1].split()[0] not in ("Z", "X")


def _wait_gone(pids: list[int], timeout: float = 3.0) -> list[int]:
    end = time.monotonic() + timeout
    running = [p for p in pids if _alive(p)]
    while running and time.monotonic() < end:
        time.sleep(0.05)
        running = [p for p in running if _alive(p)]
    return running


def _group_members(pgids: set[int]) -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if fields[0] not in ("Z", "X") and int(fields[2]) in pgids:
            found.append(int(entry.name))
    return found


def _recorded_pids(record: Path) -> list[int]:
    if not record.exists():
        return []
    return [json.loads(line)["pid"] for line in record.read_text().splitlines() if line]


# ---- route, fields, measures -------------------------------------------------------------------------------------


@pytest.mark.parametrize("level,document_type", [
    (None, None), ("public", None), ("internal", None), ("confidential", None), ("personal", None),
    ("public", "offer"), (None, "unknown_type"), ("public", "unknown_type"),
])
def test_result_engine_and_level_follow_the_route(tmp_path, level, document_type):
    route = route_engine(level, document_type)
    result = service.read_scan(_request(_png(), level=level, document_type=document_type),
                               limits=_limits(), resolve=_tools(tmp_path))
    assert result.engine == route.engine == "tesseract"
    assert result.level == route.level
    assert route.leaves_platform is False


def test_every_result_records_engine_version_languages_and_confidence(tmp_path):
    content = synthetic.as_tiff([synthetic.pattern_page(seed=1), synthetic.pattern_page(seed=2)])
    result = service.read_scan(_request(content), limits=_limits(), resolve=_tools(tmp_path))
    assert result.engine == "tesseract"
    assert result.engine_version == "tesseract 5.3.0"
    assert result.languages == ("ara", "fra")
    assert result.format == "tiff"
    assert result.confidence == 90.0
    assert result.trust == "untrusted"
    assert result.source == "ocr:tesseract"
    assert [p.number for p in result.pages] == [1, 2]
    assert [p.confidence for p in result.pages] == [90.0, 90.0]
    assert all(p.text == "bonjour" and p.word_count == 1 for p in result.pages)


def test_result_copies_the_worker_document_measures(tmp_path):
    body = f'''
import json, sys
page = {{"number": 1, "text": "x", "confidence": 90.0, "word_count": 1, "script": "latin",
        "empty": False, "truncated": False, "needs_review": False}}
answer = {{"engine_version": "tesseract 5.3.0", "pages": [page], "confidence": 42.5, "needs_review": True}}
open(sys.argv[1] + "/result.json", "w").write(json.dumps(answer))
'''
    result = service.read_scan(_request(_png()), limits=_limits(), resolve=_tools(tmp_path),
                               worker_argv=_worker(tmp_path, body))
    assert result.confidence == 42.5
    assert result.needs_review is True
    assert result.pages[0].confidence == 90.0 and result.pages[0].needs_review is False


# ---- files -------------------------------------------------------------------------------------------------------


def _five_outcomes(tmp_path: Path):
    """(name, callable) for success, rejection, timeout, tool failure, worker crash."""
    crash = _worker(tmp_path, "import sys\nsys.exit(1)\n")
    return [
        ("success", lambda: service.read_scan(_request(_png()), limits=_limits(), resolve=_tools(tmp_path))),
        ("rejection", lambda: service.read_scan(_request(b"GIF89a" + b"0" * 20), limits=_limits(),
                                                resolve=_tools(tmp_path))),
        ("timeout", lambda: service.read_scan(
            _request(_png()), limits=_limits(deadline_s=1, kill_grace_s=2),
            resolve=_tools(tmp_path, tesseract={"sleep_s": 30}))),
        ("tool_failure", lambda: service.read_scan(
            _request(_png()), limits=_limits(), resolve=_tools(tmp_path, tesseract={"exit_code": 1}))),
        ("worker_crash", lambda: service.read_scan(_request(_png()), limits=_limits(), resolve=_tools(tmp_path),
                                                   worker_argv=crash)),
    ]


def test_temp_dir_removed_on_every_outcome(tmp_path, monkeypatch):
    root = tmp_path / "tmproot"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    outcomes = _five_outcomes(tmp_path)
    for name, call in outcomes:
        try:
            call()
        except OcrError:
            assert name != "success"
        else:
            assert name == "success"
        assert list(root.iterdir()) == [], name


def test_nothing_written_outside_the_temp_dir(tmp_path, monkeypatch):
    root, cwd, home = tmp_path / "tmproot", tmp_path / "cwd", tmp_path / "home"
    for path in (root, cwd, home):
        path.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("HOME", str(home))
    resolve = _tools(tmp_path)  # fake tools also call tempfile.mkstemp() (TMPDIR is the private directory)
    result = service.read_scan(_request(_png()), limits=_limits(), resolve=resolve)
    assert result.pages
    assert list(root.iterdir()) == []
    assert list(cwd.iterdir()) == []
    assert list(home.iterdir()) == []


# ---- R5a: the whole call is bounded ------------------------------------------------------------------------------


def _timed(call):
    began = time.monotonic()
    with pytest.raises(OcrTimeout):
        call()
    return time.monotonic() - began


_FAST = dict(deadline_s=1, kill_grace_s=2)


def test_deadline_with_slow_probe(tmp_path):
    resolve = _tools(tmp_path, tesseract={"probe_sleep_s": 30})
    assert _timed(lambda: service.read_scan(_request(_png()), limits=_limits(**_FAST), resolve=resolve)) < 3.0


def test_deadline_with_slow_tool(tmp_path):
    resolve = _tools(tmp_path, tesseract={"sleep_s": 30})
    assert _timed(lambda: service.read_scan(_request(_png()), limits=_limits(**_FAST), resolve=resolve)) < 3.0


def test_deadline_with_slow_page_preparation(tmp_path):
    resolve = _tools(tmp_path, pdftoppm={"sleep_s": 30})
    assert _timed(lambda: service.read_scan(_request(_pdf()), limits=_limits(**_FAST), resolve=resolve)) < 3.0


def test_deadline_with_slow_worker(tmp_path):
    record = tmp_path / "grandchild.pid"
    body = f'''
import subprocess, sys, time
g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
open({str(record)!r}, "w").write(str(g.pid))
time.sleep(30)
'''
    resolve = _tools(tmp_path)
    worker_argv = _worker(tmp_path, body)
    elapsed = _timed(lambda: service.read_scan(_request(_png()), limits=_limits(**_FAST), resolve=resolve,
                                               worker_argv=worker_argv))
    assert elapsed < 3.0
    assert record.exists()
    assert _wait_gone([int(record.read_text())]) == []


def test_default_worker_command_is_isolated_without_bytecode(tmp_path, monkeypatch):
    calls = []
    real_start = service.start

    def spy(argv, **kwargs):
        calls.append(list(argv))
        return real_start(argv, **kwargs)

    root = tmp_path / "tmproot"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    monkeypatch.setattr(service, "start", spy)
    service.read_scan(_request(_png()), limits=_limits(), resolve=_tools(tmp_path))
    assert calls, "the read started no process"
    argv = calls[0]
    assert argv[:4] == [sys.executable, "-I", "-B", str(Path(service.__file__).resolve().with_name("worker.py"))]
    assert len(argv) == 5 and Path(argv[4]).parent == root


def test_deadline_counts_parent_preparation(tmp_path, monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("no process may start when no time is left")

    monkeypatch.setattr(runner.subprocess, "Popen", forbidden)
    with pytest.raises(OcrTimeout) as info:
        service.read_scan(_request(_png()), limits=_limits(deadline_s=0), resolve=_tools(tmp_path))
    assert info.value.step == "deadline"
    assert calls == []


# ---- R5d: nothing survives a read --------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["success", "rejection", "timeout", "tool_failure", "worker_crash"])
def test_no_process_survives_a_read(tmp_path, path):
    record = tmp_path / "pids.jsonl"
    sleeper = tmp_path / "sleeper.pid"
    crash = _worker(tmp_path, f'''
import subprocess, sys
g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
open({str(sleeper)!r}, "w").write(str(g.pid))
sys.exit(1)
''')
    cases = {
        "success": (_png(), {}, None),
        "rejection": (_pdf(), {"pdfinfo": {"exit_code": 1}}, None),
        "timeout": (_png(), {"tesseract": {"sleep_s": 30}}, None),
        "tool_failure": (_png(), {"tesseract": {"exit_code": 1, "sleep_s": 0.2}}, None),
        "worker_crash": (_png(), {}, crash),
    }
    content, tool_kw, worker_argv = cases[path]
    resolve = _tools(tmp_path, record=record, **tool_kw)
    limits = _limits(deadline_s=3, kill_grace_s=2) if path == "timeout" else _limits()  # time to start the tool
    try:
        service.read_scan(_request(content), limits=limits, resolve=resolve, worker_argv=worker_argv)
    except OcrError:
        assert path != "success"
    pids = _recorded_pids(record)
    if sleeper.exists():
        pids.append(int(sleeper.read_text()))
    assert pids, "the path started nothing: the test would prove nothing"
    assert _wait_gone(pids) == []


def test_repeated_crashing_reads_leave_nothing_running(tmp_path):
    record = tmp_path / "groups.txt"
    worker_argv = _worker(tmp_path, f'''
import os, subprocess, sys
g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
open({str(record)!r}, "a").write(str(os.getpgid(0)) + " " + str(g.pid) + "\\n")
sys.exit(1)
''')
    resolve = _tools(tmp_path)
    for _ in range(20):
        with pytest.raises(OcrEngineFailed):
            service.read_scan(_request(_png()), limits=_limits(), resolve=resolve, worker_argv=worker_argv)
    rows = [line.split() for line in record.read_text().splitlines()]
    assert len(rows) == 20
    groups = {int(r[0]) for r in rows}
    grandchildren = [int(r[1]) for r in rows]
    assert len(groups) == 20
    assert _wait_gone(grandchildren) == []
    assert _group_members(groups) == []


# ---- R5b / R5c ---------------------------------------------------------------------------------------------------


def test_oversized_worker_answer_is_unreadable(tmp_path):
    limits = _limits(max_pages=1, max_page_chars=1)
    body = f'''
import sys
open(sys.argv[1] + "/result.json", "wb").write(b"x" * {limits.result_bytes + 10})
'''
    with pytest.raises(OcrEngineFailed) as info:
        service.read_scan(_request(_png()), limits=limits, resolve=_tools(tmp_path),
                          worker_argv=_worker(tmp_path, body))
    assert info.value.reason == "unreadable_output"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _png_with_header(width: int, height: int) -> bytes:
    """A PNG header declaring a size with a tiny body."""
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(b"\x00")) + _chunk(b"IEND", b""))


def _hostile_cases(tmp_path: Path):
    png = _png()
    tiff3 = synthetic.as_tiff([synthetic.pattern_page(seed=i) for i in range(3)])
    exits_1 = _worker(tmp_path, "import sys\nsys.exit(1)\n")
    return [
        ("empty", b"", {}, ScanRejected, "empty"),
        ("oversize", png, {"max_bytes": len(png) - 1}, ScanRejected, "too_large"),
        ("gif", b"GIF89a" + b"\0" * 64, {}, ScanRejected, "unsupported_format"),
        ("truncated_png", png[: len(png) // 2], {}, ScanRejected, "malformed"),
        ("bomb_header", _png_with_header(100_000, 100_000), {}, ScanRejected, "image_too_large"),
        ("too_many_frames", tiff3, {"max_pages": 2}, ScanRejected, "too_many_pages"),
        ("pdf_info_fails", _pdf(), {}, ScanRejected, "malformed"),
        ("worker_exits_without_answer", png, {}, OcrEngineFailed, "tool_failed"),
    ], exits_1


@pytest.mark.parametrize("index", range(8))
def test_hostile_inputs_end_in_documented_errors(tmp_path, index):
    cases, exits_1 = _hostile_cases(tmp_path)
    name, content, limit_kw, expected, code = cases[index]
    kw = {}
    resolve = _tools(tmp_path, pdfinfo={"exit_code": 1})
    if name == "worker_exits_without_answer":
        kw["worker_argv"] = exits_1
    with pytest.raises(expected) as info:
        service.read_scan(_request(content), limits=_limits(**limit_kw), resolve=resolve, **kw)
    assert info.value.reason == code, name
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_missing_tool_or_language_is_unavailable(tmp_path):
    only_pdf_tools = fake_tools.combine(
        fake_tools.fake_pdfinfo(1, directory=tmp_path / "t1"), fake_tools.fake_pdftoppm(_png(), directory=tmp_path / "t1"))
    with pytest.raises(OcrEngineUnavailable) as info:
        service.read_scan(_request(_png()), limits=_limits(), resolve=only_pdf_tools)
    assert info.value.reason == "tool_missing"

    fra_only = fake_tools.fake_tesseract(TXT, TSV, langs=("fra",), directory=tmp_path / "t2")
    with pytest.raises(OcrEngineUnavailable) as info:
        service.read_scan(_request(_png()), limits=_limits(), resolve=fra_only)
    assert info.value.reason == "language_data_missing"

    no_poppler = fake_tools.fake_tesseract(TXT, TSV, directory=tmp_path / "t3")
    with pytest.raises(OcrEngineUnavailable) as info:
        service.read_scan(_request(_pdf()), limits=_limits(), resolve=no_poppler)
    assert info.value.reason == "tool_missing"
    assert service.read_scan(_request(_png()), limits=_limits(), resolve=no_poppler).pages  # images still work


# ---- health ------------------------------------------------------------------------------------------------------


def test_health_degraded_without_tools_and_ok_with_fakes(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_health_ok", None)
    nothing = service.health(resolve=lambda name: None)
    assert nothing.status == "degraded"
    assert nothing.details == {"missing": ["tesseract", "pdfinfo", "pdftoppm"]}

    partial = fake_tools.fake_tesseract(TXT, TSV, directory=tmp_path / "a")
    assert service.health(resolve=partial).details == {"missing": ["pdfinfo", "pdftoppm"]}

    fra_only = _tools(tmp_path / "b", tesseract={"langs": ("fra",)})
    assert service.health(resolve=fra_only).details == {"missing": ["lang:ara"]}

    ok = service.health(resolve=_tools(tmp_path / "c"))
    assert ok.status == "ok"
    assert ok.details == {"engine": "tesseract", "version": "tesseract 5.3.0", "languages": ["ara", "fra"], "pdf": True}
    assert service.health(resolve=lambda name: None).status == "ok"  # a successful probe is cached


def test_health_never_raises(monkeypatch):
    monkeypatch.setattr(service, "_health_ok", None)

    def boom(name):
        raise RuntimeError("resolver failed")

    assert service.health(resolve=boom).status == "degraded"


def test_reference_never_reaches_a_log_record(tmp_path, caplog):
    sentinel = "SENTINEL-reference-0001"
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    service.read_scan(_request(_png(), reference=sentinel), limits=_limits(), resolve=_tools(tmp_path))
    with pytest.raises(ScanRejected):
        service.read_scan(_request(b"GIF89a" + b"\0" * 64, reference=sentinel), limits=_limits(),
                          resolve=_tools(tmp_path))
    with pytest.raises(OcrEngineFailed):
        service.read_scan(_request(_png(), reference=sentinel), limits=_limits(), resolve=_tools(tmp_path),
                          worker_argv=["/nonexistent-worker-for-test"])
    assert len(caplog.records) >= 3, "the reads logged too little: the test would prove nothing"
    for record in caplog.records:
        assert sentinel not in str(record.msg)
        assert all(sentinel not in str(arg) for arg in (record.args if isinstance(record.args, tuple) else ()))
        assert sentinel not in record.getMessage()
