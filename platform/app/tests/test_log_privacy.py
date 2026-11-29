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
LEVELS = {"debug", "info", "warning", "error", "exception", "critical"}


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


def _receiver(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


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
            receiver = _receiver(node.func.value)
            if node.func.attr not in LEVELS | {"log"} or receiver is None or "log" not in receiver.lower():
                continue
            template = _first_template(node)
            if template is None:
                continue
            checked += 1
            if not (isinstance(template, ast.Constant) and isinstance(template.value, str)):
                offenders.append(f"{path.relative_to(PLATFORM)}:{node.lineno}")
    assert checked > 20, "the scan found almost no log call: it would prove nothing"
    assert offenders == []
