import asyncio
import io
import json
import logging
import logging.config

import pytest
import uvicorn.config
from opentelemetry import trace

from kernel import telemetry
from kernel.telemetry import logs as logs_module

SENTINEL = "SENTINEL-7f3a-log-text"
KEYS = {
    "ts", "level", "logger", "module", "service", "event", "message",
    "request_id", "trace_id", "span_id",
}
NAMES = ("", "afi", "app", "kernel", "modules", "uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture(autouse=True)
def restore_logging():
    saved = {}
    for name in NAMES:
        lg = logging.getLogger(name)
        saved[name] = (list(lg.handlers), lg.level, lg.disabled, lg.propagate)
    service = logs_module._service
    yield
    for name, (handlers, level, disabled, propagate) in saved.items():
        lg = logging.getLogger(name)
        lg.handlers[:] = handlers
        lg.setLevel(level)
        lg.disabled = disabled
        lg.propagate = propagate
    logs_module._service = service


def _lines(buf: io.StringIO) -> list[dict]:
    return [json.loads(x) for x in buf.getvalue().splitlines() if x]


def _setup(service: str = "api") -> io.StringIO:
    buf = io.StringIO()
    telemetry.configure_logging(service, stream=buf)
    return buf


def test_line_is_template_only():
    buf = _setup()
    logging.getLogger("modules.ocr.service").info("ocr read reference=%s", SENTINEL)
    lines = _lines(buf)
    assert len(lines) == 1
    assert lines[0]["message"] == "ocr read reference=%s"
    assert SENTINEL not in buf.getvalue()


def test_exception_text_and_extra_never_written():
    buf = _setup()
    log = logging.getLogger("modules.ocr.service")
    try:
        raise ValueError(SENTINEL)
    except ValueError:
        log.exception("failed", extra={"prompt": SENTINEL})
    lines = _lines(buf)
    assert len(lines) == 1
    assert lines[0]["error_type"] == "ValueError"
    assert SENTINEL not in buf.getvalue()
    assert "Traceback" not in buf.getvalue()


def test_non_str_message_is_type_name():
    buf = _setup()
    logging.getLogger("kernel.x").error(ValueError(SENTINEL))
    lines = _lines(buf)
    assert len(lines) == 1
    assert lines[0]["message"] == "<ValueError>"
    assert SENTINEL not in buf.getvalue()


def test_exact_key_set():
    buf = _setup()
    log = logging.getLogger("modules.guards.service")
    log.info("plain")
    try:
        raise KeyError("k")
    except KeyError:
        log.exception("boom")
    lines = _lines(buf)
    assert len(lines) == 2
    assert set(lines[0]) == KEYS
    assert set(lines[1]) == KEYS | {"error_type"}
    assert lines[0]["service"] == "api"
    assert lines[0]["request_id"] is None and lines[0]["trace_id"] is None
    assert lines[0]["ts"].endswith("+00:00")


def test_module_field_from_logger_name():
    buf = _setup()
    for name in ("modules.proc_or.service", "afi.guards", "app.bus", "kernel.events", "other.lib.x"):
        logging.getLogger(name).warning("x")
    got = [(x["logger"], x["module"]) for x in _lines(buf)]
    assert got == [
        ("modules.proc_or.service", "proc_or"),
        ("afi.guards", "guards"),
        ("app.bus", "app"),
        ("kernel.events", "kernel"),
        ("other.lib.x", "other"),
    ]


def test_event_is_file_and_line():
    buf = _setup()
    logging.getLogger("app.bus").info("here")
    lines = _lines(buf)
    assert len(lines) == 1
    assert lines[0]["event"].startswith("test_telemetry_logs.py:")
    assert lines[0]["event"].split(":")[1].isdigit()


def test_request_and_trace_ids_in_line():
    buf = _setup()
    span = trace.NonRecordingSpan(
        trace.SpanContext(trace_id=0xABC123, span_id=0xDEF456, is_remote=False, trace_flags=trace.TraceFlags(1))
    )
    with telemetry.request_scope() as request_id, trace.use_span(span):
        logging.getLogger("app.bus").warning("inside")
        ids = telemetry.current_ids()
        assert ids == (format(0xABC123, "032x"), format(0xDEF456, "016x"))
    lines = _lines(buf)
    assert len(lines) == 1
    assert lines[0]["request_id"] == request_id
    assert (lines[0]["trace_id"], lines[0]["span_id"]) == ids


def test_root_stays_warning_and_third_party_info_is_dropped():
    buf = _setup()
    assert logging.getLogger().level == logging.WARNING
    assert logging.getLogger("modules").level == logging.INFO
    logging.getLogger("somelib").info("dropped")
    logging.getLogger("somelib").warning("kept")
    lines = _lines(buf)
    assert [x["logger"] for x in lines] == ["somelib"]


def test_uvicorn_error_handler_replaced():
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    assert logging.getLogger("uvicorn").handlers
    buf = _setup("api")
    assert logging.getLogger("uvicorn").handlers == []
    assert logging.getLogger("uvicorn.error").handlers == []
    assert logging.getLogger("uvicorn.access").handlers == []
    try:
        raise RuntimeError(SENTINEL)
    except RuntimeError:
        logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=True)
    logging.getLogger("uvicorn.access").warning('%s - "GET /x?q=%s HTTP/1.1" 200', "1.2.3.4", SENTINEL)
    lines = _lines(buf)
    assert len(lines) == 1
    assert lines[0]["logger"] == "uvicorn.error"
    assert lines[0]["error_type"] == "RuntimeError"
    assert SENTINEL not in buf.getvalue()

    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    _setup("worker")
    assert logging.getLogger("uvicorn").handlers  # untouched for the worker


def test_third_party_records_carry_no_text():
    # a real uvicorn lifespan failure whose exception holds a sentinel
    async def app(scope, receive, send):
        await receive()
        raise RuntimeError(SENTINEL)

    from uvicorn.lifespan.on import LifespanOn

    config = uvicorn.Config(app, lifespan="on")  # applies uvicorn's own logging config
    buf = _setup("api")
    lifespan = LifespanOn(config)

    async def run() -> None:
        task = asyncio.create_task(lifespan.main())
        await lifespan.startup()
        await task

    asyncio.run(run())
    # celery's control shutdown message, with a sentinel in text and arguments
    logging.getLogger("celery.worker.control").warning("Shutdown requested: %s", SENTINEL)
    logging.getLogger("kombu.common").error(f"broken {SENTINEL}")
    lines = _lines(buf)
    assert {x["logger"] for x in lines} >= {"celery.worker.control", "kombu.common"}
    for line in lines:
        assert line["message"] is None
        assert set(line) <= KEYS | {"error_type"}
    assert any(x.get("error_type") == "RuntimeError" for x in lines if x["logger"].startswith("uvicorn"))
    assert SENTINEL not in buf.getvalue()


def test_get_logger_lazy_handler_is_single():
    afi = logging.getLogger("afi")
    afi.handlers[:] = []
    root = logging.getLogger()
    marked = [h for h in root.handlers if getattr(h, "_afi_telemetry", False)]
    for h in marked:
        root.removeHandler(h)
    first = telemetry.get_logger("alpha")
    second = telemetry.get_logger("beta")
    assert first.name == "afi.alpha" and second.name == "afi.beta"
    assert len(afi.handlers) == 1
    assert afi.level == logging.INFO
    assert isinstance(afi.handlers[0].formatter, telemetry.JsonFormatter)


def test_configure_logging_is_idempotent():
    _setup()
    _setup()
    buf = _setup()
    marked = [h for h in logging.getLogger().handlers if getattr(h, "_afi_telemetry", False)]
    assert len(marked) == 1
    assert not [h for h in logging.getLogger("afi").handlers if getattr(h, "_afi_telemetry", False)]
    logging.getLogger("app.bus").info("once")
    assert len(_lines(buf)) == 1


def test_module_package_logger_without_prefix_keeps_template():
    buf = _setup()
    logging.getLogger("dalila_conversation").warning("turn refused code=%s", SENTINEL)
    logging.getLogger("some_vendor_lib").warning("turn refused code=%s", SENTINEL)
    first, second = _lines(buf)
    assert first["message"] == "turn refused code=%s"
    assert first["module"] == "dalila_conversation"
    assert second["message"] is None
    assert SENTINEL not in buf.getvalue()


def test_module_directories_are_read_once():
    assert "dalila_conversation" in logs_module._MODULE_NAMES
    assert "proc_assistant" in logs_module._MODULE_NAMES
    assert isinstance(logs_module._MODULE_NAMES, frozenset)
