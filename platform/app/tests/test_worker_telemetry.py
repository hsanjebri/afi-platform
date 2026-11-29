import io
import json
import logging
from types import SimpleNamespace

from celery.app.trace import LOG_FAILURE
from celery.signals import before_task_publish
from opentelemetry import trace

import app.worker as worker
from kernel.telemetry import capture, current_request_id, operation_span, request_scope
from kernel.telemetry.logs import _MARK
from kernel.telemetry.testing import captured_telemetry, preserved_logging, text_of_span

SENTINEL = "SENTINEL-7f3a"
CARRIED_ID = "ab" * 16
CARRIED_TRACEPARENT = "00-" + "1" * 32 + "-" + "2" * 16 + "-01"


@worker.celery.task(name="test_worker_telemetry.fail")
def _fail() -> None:
    raise ValueError(SENTINEL)


@worker.celery.task(name="test_worker_telemetry.read_id")
def _read_id() -> str | None:
    return current_request_id()


def _task_spans(cap):
    return [s for s in cap.spans() if s.name.startswith("task ")]


def test_task_run_has_span_and_minted_request_id():
    with captured_telemetry() as cap:
        result = worker.ping.apply()
        assert result.get() == "pong"
        spans = _task_spans(cap)
        assert [s.name for s in spans] == ["task platform.ping"]
        attrs = dict(spans[0].attributes)
        assert attrs["afi.task"] == "platform.ping"
        assert attrs["afi.outcome"] == "ok"
        assert len(attrs["afi.request_id"]) == 32
        assert spans[0].kind == trace.SpanKind.CONSUMER
        assert ("afi.task.runs", {"afi.task": "platform.ping", "afi.outcome": "ok"}, 1) in cap.points()


def test_publish_headers_carry_request_and_trace():
    with captured_telemetry() as cap:
        with request_scope() as request_id, operation_span("publisher"):
            headers: dict = {}
            before_task_publish.send(sender="platform.ping", headers=headers)
            assert headers == capture()
        assert cap.spans()
        assert headers["afi_request_id"] == request_id
        assert headers["traceparent"].startswith("00-")


def test_prerun_restores_carried_ids():
    with captured_telemetry() as cap:
        result = _read_id.apply(headers={"afi_request_id": CARRIED_ID, "traceparent": CARRIED_TRACEPARENT})
        assert result.get() == CARRIED_ID
        spans = _task_spans(cap)
        assert len(spans) == 1
        assert dict(spans[0].attributes)["afi.request_id"] == CARRIED_ID
        assert format(spans[0].context.trace_id, "032x") == "1" * 32


def test_failed_task_outcome_error():
    with captured_telemetry() as cap:
        result = _fail.apply()
        assert result.failed()
        spans = _task_spans(cap)
        assert len(spans) == 1
        assert dict(spans[0].attributes)["afi.outcome"] == "error"
        assert dict(spans[0].attributes)["afi.task"] == "test_worker_telemetry.fail"
        assert all(SENTINEL not in text_of_span(s) for s in cap.spans())
        assert SENTINEL not in repr(cap.points())


def test_celery_failure_text_never_logged():
    with captured_telemetry() as cap, preserved_logging():
        worker.install_json_logging()
        buffer = io.StringIO()
        handlers = [h for h in logging.getLogger().handlers if getattr(h, _MARK, False)]
        assert handlers
        for handler in handlers:
            handler.setStream(buffer)
        _fail.apply()
        try:
            raise ValueError(SENTINEL)
        except ValueError:
            logging.getLogger("celery.app.trace").error(
                LOG_FAILURE, {"name": SENTINEL, "id": SENTINEL, "description": SENTINEL, "exc": SENTINEL},
                exc_info=True,
            )
        lines = [json.loads(line) for line in buffer.getvalue().splitlines()]
        assert any(line["logger"] == "celery.app.trace" and line["message"] is None for line in lines)
        assert SENTINEL not in buffer.getvalue()
        assert cap.spans()
        assert all(SENTINEL not in text_of_span(s) for s in cap.spans())


def test_unknown_task_name_bounded():
    with captured_telemetry() as cap:
        stand_in = SimpleNamespace(name=f"{SENTINEL} text", request=SimpleNamespace(headers=None))
        celery_internal = SimpleNamespace(name="celery.backend_cleanup", request=SimpleNamespace(headers=None))
        for task_id, task in (("t-unknown", stand_in), ("t-internal", celery_internal)):
            worker.open_task_span(task_id=task_id, task=task)
            worker.close_task_span(task_id=task_id, task=task, state="SUCCESS")
        spans = _task_spans(cap)
        assert [s.name for s in spans] == ["task unregistered", "task unregistered"]
        assert all(dict(s.attributes)["afi.task"] == "unregistered" for s in spans)
        assert all(SENTINEL not in text_of_span(s) for s in spans)
        assert all(SENTINEL not in repr(p) for p in cap.points())


def test_setup_logging_receiver_installs_json_handler():
    from celery.signals import setup_logging
    with preserved_logging():
        root = logging.getLogger()
        for handler in [h for h in root.handlers if getattr(h, _MARK, False)]:
            root.removeHandler(handler)
        assert worker.install_json_logging in [r() for r in (x[1] for x in setup_logging.receivers)]
        setup_logging.send(sender=None)
        marked = [h for h in root.handlers if getattr(h, _MARK, False)]
        assert len(marked) == 1


def test_stdout_redirect_disabled():
    assert worker.celery.conf.worker_redirect_stdouts is False
