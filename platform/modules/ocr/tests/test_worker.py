"""The OCR worker run as a real subprocess (`python -I -B worker.py <dir>`) with fake tools (no system package)."""
import json
import shutil
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

import modules.ocr
from modules.ocr import tesseract
from modules.ocr.contract import DEFAULT_LIMITS, OcrLimits
from modules.ocr.protocol import ERROR_FILE, REQUEST_FILE, RESULT_FILE, WorkerError, WorkerPage, WorkerRequest, WorkerResult, read_answer
from modules.ocr.runner import resolve_tools
from modules.ocr.tests import fake_tools, synthetic

PLATFORM_ROOT = Path(modules.ocr.__file__).resolve().parents[2]
WORKER = PLATFORM_ROOT / "modules" / "ocr" / "worker.py"
MARKER = "AFI-FICTITIOUS-MARKER-7731"
HEADER = "\t".join(tesseract.TSV_COLUMNS)
TSV = HEADER + "\n" + "\t".join(["5", "1", "1", "1", "1", "1", "0", "0", "10", "10", "90", "bonjour"]) + "\n"
TXT = "bonjour\n"


def _limits(**changes) -> OcrLimits:
    return replace(DEFAULT_LIMITS, probe_timeout_s=5, tesseract_timeout_s=10, pdfinfo_timeout_s=5,
                   pdftoppm_timeout_s=5, **changes)


def _setup(tmp_path: Path, content: bytes, fmt: str, resolve, *, limits: OcrLimits | None = None,
           tools: dict | None = None) -> Path:
    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "in.bin").write_bytes(content)
    request = WorkerRequest(
        format=fmt,
        languages=("ara", "fra"),
        limits=asdict(limits or _limits()),
        tools=tools if tools is not None else resolve_tools(resolve),
        seconds_left=30.0,
    )
    (workdir / REQUEST_FILE).write_text(request.model_dump_json(), encoding="utf-8")
    return workdir


def _run(workdir: Path, *, worker: Path = WORKER, cwd: Path = PLATFORM_ROOT, flags: tuple[str, ...] = ("-I", "-B")):
    return subprocess.run(
        [sys.executable, *flags, str(worker), str(workdir)],
        cwd=cwd,
        capture_output=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
    )


def _png() -> bytes:
    return synthetic.as_png(synthetic.blank_page())


@pytest.mark.parametrize("fmt", ["png", "tiff", "pdf"])
def test_worker_writes_a_result_for_png_tiff_and_pdf(tmp_path, fmt):
    pages = [synthetic.pattern_page(seed=1), synthetic.pattern_page(seed=2)]
    content = {"png": _png(), "tiff": synthetic.as_tiff(pages), "pdf": synthetic.as_pdf(pages)}[fmt]
    resolve = fake_tools.combine(
        fake_tools.fake_tesseract(TXT, TSV),
        fake_tools.fake_pdfinfo(2),
        fake_tools.fake_pdftoppm(_png()),
    )
    workdir = _setup(tmp_path, content, fmt, resolve)
    done = _run(workdir)
    assert done.returncode == 0
    assert not (workdir / ERROR_FILE).exists()
    answer = read_answer(workdir, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerResult)
    assert [p.number for p in answer.pages] == ([1] if fmt == "png" else [1, 2])
    assert answer.engine_version == "tesseract 5.3.0"
    assert all(p.text == "bonjour" and p.confidence == 90.0 and p.word_count == 1 for p in answer.pages)
    pages_back = [WorkerPage(**p.model_dump()) for p in answer.pages]
    assert answer.confidence == tesseract.document_confidence(pages_back) == 90.0
    assert answer.needs_review == tesseract.document_needs_review(pages_back) is False


@pytest.mark.parametrize("flags", [("-I", "-B"), ("-I",)])  # the worker also sets the flag itself
def test_worker_writes_no_bytecode(tmp_path, flags):
    root = tmp_path / "copy"
    (root / "modules").mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "tests")
    shutil.copytree(PLATFORM_ROOT / "kernel", root / "kernel", ignore=ignore)
    shutil.copy(PLATFORM_ROOT / "modules" / "__init__.py", root / "modules" / "__init__.py")
    shutil.copytree(PLATFORM_ROOT / "modules" / "ocr", root / "modules" / "ocr", ignore=ignore)
    shutil.copytree(PLATFORM_ROOT / "modules" / "guards", root / "modules" / "guards", ignore=ignore)
    before = sorted(p.relative_to(root) for p in root.rglob("*"))
    assert not [p for p in before if "__pycache__" in p.parts]
    workdir = _setup(tmp_path, _png(), "png", fake_tools.fake_tesseract(TXT, TSV))
    done = _run(workdir, worker=root / "modules" / "ocr" / "worker.py", cwd=tmp_path, flags=flags)
    assert done.returncode == 0 and (workdir / RESULT_FILE).is_file()
    after = sorted(p.relative_to(root) for p in root.rglob("*"))
    assert after == before


def test_worker_starts_only_the_listed_tools(tmp_path):
    record = tmp_path / "record.jsonl"
    resolve = fake_tools.combine(
        fake_tools.fake_tesseract(TXT, TSV, record=record),
        fake_tools.fake_pdfinfo(2, record=record),
        fake_tools.fake_pdftoppm(_png(), record=record),
    )
    tools = resolve_tools(resolve)
    pages = [synthetic.pattern_page(seed=1), synthetic.pattern_page(seed=2)]
    workdir = _setup(tmp_path, synthetic.as_pdf(pages), "pdf", resolve, tools=tools)
    assert _run(workdir).returncode == 0
    runs = [json.loads(line) for line in record.read_text().splitlines()]
    assert {r["argv"][0] for r in runs} == set(tools.values())
    assert len(runs) == 2 + 1 + 2 + 2  # two probes, pdfinfo, pdftoppm and tesseract per page


@pytest.mark.parametrize(
    "content, fmt, limits, reason",
    [
        (_png()[:60], "png", None, "malformed"),
        (synthetic.as_tiff([synthetic.pattern_page(seed=i) for i in range(3)]), "tiff", _limits(max_pages=2),
         "too_many_pages"),
    ],
)
def test_worker_reports_rejections_as_error_json(tmp_path, content, fmt, limits, reason):
    workdir = _setup(tmp_path, content, fmt, fake_tools.fake_tesseract(TXT, TSV), limits=limits)
    done = _run(workdir)
    assert done.returncode == 0
    assert not (workdir / RESULT_FILE).exists()
    answer = read_answer(workdir, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerError)
    assert (answer.kind, answer.reason) == ("rejected", reason)


def test_worker_reports_a_missing_tesseract_as_unavailable(tmp_path):
    workdir = _setup(tmp_path, _png(), "png", None, tools={"tesseract": None, "pdfinfo": None, "pdftoppm": None})
    assert _run(workdir).returncode == 0
    answer = read_answer(workdir, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerError)
    assert (answer.kind, answer.reason) == ("unavailable", "tool_missing")


def test_worker_prints_nothing(tmp_path):
    marked = synthetic.with_metadata_marker("tiff", MARKER)
    crashing = fake_tools.fake_tesseract(TXT, TSV, stdout=MARKER.encode(), stderr=MARKER.encode(), exit_code=1)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    ok = _setup(tmp_path / "a", marked, "tiff", fake_tools.fake_tesseract(TXT, TSV, stdout=MARKER.encode()))
    bad = _setup(tmp_path / "b", marked, "tiff", crashing)
    done_ok, done_bad = _run(ok), _run(bad)
    assert (done_ok.stdout, done_ok.stderr) == (b"", b"")
    assert (done_bad.stdout, done_bad.stderr) == (b"", b"")
    answer = read_answer(bad, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerError) and (answer.kind, answer.reason) == ("failed", "tool_failed")


_OVERFLOW_TOOL = '''\
import signal, sys
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("tesseract 5.3.0"); sys.exit(0)
if args[:1] == ["--list-langs"]:
    print("List of available languages (2):\\nara\\nfra"); sys.exit(0)
if {default_signal!r}:
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)  # dies from the signal, like tesseract and pdftoppm
with open(args[1] + ".txt", "wb") as f:
    f.write(b"x" * 1_000_000)
'''


def test_tool_writing_past_the_file_limit_fails(tmp_path):
    # Python tool: the signal stays ignored in a fresh interpreter, so the write fails with EFBIG
    workdir = _setup(tmp_path, _png(), "png", fake_tools.fake_tesseract(TXT, TSV, write_bytes=1_000_000),
                     limits=_limits(worker_file_bytes=200_000))
    assert _run(workdir).returncode == 0
    answer = read_answer(workdir, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerError)
    assert (answer.kind, answer.reason, answer.page) == ("failed", "tool_failed", 1)


def test_tool_killed_by_the_file_limit_signal_fails(tmp_path):
    path = fake_tools.fake_worker(_OVERFLOW_TOOL.format(default_signal=True), directory=tmp_path / "bin")
    workdir = _setup(tmp_path, _png(), "png", None, limits=_limits(worker_file_bytes=200_000),
                     tools={"tesseract": str(path), "pdfinfo": None, "pdftoppm": None})
    assert _run(workdir).returncode == 0
    answer = read_answer(workdir, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerError)
    assert (answer.kind, answer.reason, answer.page) == ("failed", "tool_failed", 1)


def test_unexpected_exception_is_failed_tool_failed(tmp_path):
    # a tesseract path that does not exist: starting it raises an OSError, which is not an OcrError
    tools = {"tesseract": str(tmp_path / "no-such-tesseract"), "pdfinfo": None, "pdftoppm": None}
    workdir = _setup(tmp_path, _png(), "png", None, tools=tools)
    done = _run(workdir)
    assert done.returncode == 1
    assert (done.stdout, done.stderr) == (b"", b"")
    answer = read_answer(workdir, DEFAULT_LIMITS.result_bytes)
    assert isinstance(answer, WorkerError)
    assert (answer.kind, answer.reason, answer.page) == ("failed", "tool_failed", None)
