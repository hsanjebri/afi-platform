"""Logs carry templates only: a refused OCR read never prints its reference, and every platform log call has a constant template."""
import ast
import io
from pathlib import Path

import pytest

from kernel.telemetry import configure_logging
from kernel.telemetry.testing import preserved_logging
from modules.ocr import service
from modules.ocr.contract import OcrError, ScanRequest
from modules.ocr.tests import synthetic

PLATFORM = Path(__file__).resolve().parents[2]
SENTINEL = "SENTINEL-7f3a"
LEVELS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal"}


def test_ocr_reference_never_logged():
    content = synthetic.as_png(synthetic.blank_page())
    with preserved_logging():
        buf = io.StringIO()
        configure_logging("api", stream=buf)
        refused = ScanRequest(content=content, reference=SENTINEL)
        with pytest.raises(OcrError):
            service.read_scan(refused, resolve=lambda _name: None)  # no tool is found: the read is refused
        text = buf.getvalue()
    assert "ocr read refused" in text
    assert SENTINEL not in text


def _is_logger(node: ast.expr) -> bool:
    """A logger receiver: a name or attribute containing "log", or a call to get_logger / getLogger."""
    if isinstance(node, ast.Name):
        return "log" in node.id.lower()
    if isinstance(node, ast.Attribute):
        return "log" in node.attr.lower()
    if isinstance(node, ast.Call):
        return _is_logger_factory(node.func)
    return False


def _is_logger_factory(func: ast.expr) -> bool:
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
    return name in ("get_logger", "getLogger")


def _first_template(call: ast.Call) -> ast.expr | None:
    index = 1 if call.func.attr == "log" else 0
    return call.args[index] if len(call.args) > index else None


def _sources() -> list[Path]:
    found = []
    for root in ("kernel", "modules", "app"):
        for path in (PLATFORM / root).rglob("*.py"):
            if "tests" not in path.relative_to(PLATFORM).parts:
                found.append(path)
    return sorted(found)


def test_log_calls_use_constant_templates():
    checked = 0
    offenders = []
    for path in _sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr not in LEVELS | {"log"} or not _is_logger(node.func.value):
                continue
            template = _first_template(node)
            if template is None:
                continue
            checked += 1
            if not (isinstance(template, ast.Constant) and isinstance(template.value, str)):
                offenders.append(f"{path.relative_to(PLATFORM)}:{node.lineno}")
    assert checked > 20, "the scan found almost no log call: it would prove nothing"
    assert offenders == []


def test_scan_recognises_receiver_calls_and_all_levels():
    def offenders(source: str) -> int:
        count = 0
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in LEVELS | {"log"} and _is_logger(node.func.value):
                    template = _first_template(node)
                    if template is not None and not (isinstance(template, ast.Constant) and isinstance(template.value, str)):
                        count += 1
        return count

    assert offenders('get_logger("http").log(10, f"x {y}")') == 1
    assert offenders('logging.getLogger(n).info(f"x {y}")') == 1
    assert offenders('log.warn(m)') == 1
    assert offenders('self.logger.fatal("a" + b)') == 1
    assert offenders('get_logger("http").log(10, "constant")') == 0
    assert offenders('cache.info(f"x {y}")') == 0
    assert offenders('dialog.error(m)') == 1  # "log" in the name: kept strict on purpose
