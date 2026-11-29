"""Pure ASGI middleware: one server span, one metric point and one fixed log line per HTTP request."""
import inspect
import logging
import time
from typing import Any

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.trace import SpanKind

from kernel.telemetry.context import TRACEPARENT_KEY, current_request_id, restored
from kernel.telemetry.logs import get_logger
from kernel.telemetry.tracing import bounded_method, operation_span, record_measure

NATIVE_TELEMETRY_OFF = {
    "tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False,
}
QUIET_PATHS = ("/health", "/ready", "/")


def fastapi_kwargs(cls: Any = FastAPI) -> dict[str, Any]:
    """FastAPI's own telemetry is switched off only where this version has the option."""
    try:
        supported = "telemetry" in inspect.signature(cls.__init__).parameters
    except (TypeError, ValueError):
        supported = False
    return {"telemetry": dict(NATIVE_TELEMETRY_OFF)} if supported else {}


def _traceparent(scope: dict) -> dict[str, str]:
    for key, value in scope.get("headers") or ():
        if key == b"traceparent":
            try:
                return {TRACEPARENT_KEY: value.decode("ascii")}
            except UnicodeDecodeError:
                return {}
    return {}


def _template(scope: dict) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) and 0 < len(path) <= 200 else "unmatched"


class TelemetryMiddleware:
    def __init__(self, app: Any, *, service: str) -> None:
        self.app = app
        self.service = service

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        method = bounded_method(scope.get("method"))
        started = time.perf_counter()
        status = 0
        with restored(_traceparent(scope)) as request_id:
            with operation_span(
                f"HTTP {method}", kind=SpanKind.SERVER,
                attributes={"http.request.method": method, "afi.request_id": current_request_id()},
            ) as handle:
                async def send_wrapper(message: dict) -> None:
                    nonlocal status
                    if message.get("type") == "http.response.start":
                        status = message.get("status", 0)
                        headers = [(k, v) for k, v in message.get("headers") or () if k.lower() != b"x-request-id"]
                        headers.append((b"x-request-id", request_id.encode("ascii")))
                        message = {**message, "headers": headers}
                    await send(message)

                failure: BaseException | None = None
                try:
                    await self.app(scope, receive, send_wrapper)
                except BaseException as caught:
                    failure = caught
                    raise
                finally:
                    template = _template(scope)
                    if failure is not None and not status:
                        status = 500
                    try:
                        trace.get_current_span().update_name(f"HTTP {method} {template}")
                    except Exception:
                        pass
                    handle.set("http.route", template)
                    handle.set("http.response.status_code", status)
                    if failure is not None and not isinstance(failure, Exception):
                        handle.set_outcome("cancelled")
                    elif failure is not None or status >= 500:
                        handle.set_outcome("error")
                    record_measure("http", (time.perf_counter() - started) * 1000, {
                        "http.request.method": method, "http.route": template,
                        "http.response.status_code": status,
                    })
                    quiet = template in QUIET_PATHS or template.startswith("/health/")
                    get_logger("http").log(logging.DEBUG if quiet else logging.INFO, "request handled")
