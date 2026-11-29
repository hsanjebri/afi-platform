"""JSON log lines that carry templates only, never formatted text."""
import json
import logging
import re
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Literal

from kernel.telemetry.context import current_ids, current_request_id

_MARK = "_afi_telemetry"
_PLATFORM_ROOTS = ("modules", "kernel", "app")
_OWN_LOGGERS = ("afi", *_PLATFORM_ROOTS)
_UVICORN = ("uvicorn", "uvicorn.error", "uvicorn.access")
_service: str | None = None

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
LOG_LEVELS: tuple[LogLevel, ...] = ("DEBUG", "INFO", "WARNING", "ERROR")
_MODULE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\Z")
_level_overrides: dict[str, int] = {}


def _module_names() -> frozenset[str]:
    root = Path(__file__).resolve().parents[2] / "modules"
    try:
        return frozenset(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
    except OSError:
        return frozenset()


_MODULE_NAMES = _module_names()  # read once, never per record


def _is_platform(name: str) -> bool:
    """Platform loggers (constant templates, checked by a test) may print their template."""
    first = name.split(".", 1)[0]
    return first in _OWN_LOGGERS or first in _MODULE_NAMES


def _module_of(name: str) -> str:
    parts = name.split(".")
    if parts[0] in ("modules", "afi") and len(parts) > 1:
        return parts[1]
    return parts[0]


class JsonFormatter(logging.Formatter):
    """One compact JSON line per record; never calls getMessage, never reads args or traces."""

    def format(self, record: logging.LogRecord) -> str:
        trace_id, span_id = current_ids()
        message: str | None
        if not _is_platform(record.name):
            message = None  # third-party text may hold data: logger, level and class only
        elif isinstance(record.msg, str):
            message = record.msg
        else:
            message = "<" + type(record.msg).__name__ + ">"
        line = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "module": _module_of(record.name),
            "service": _service,
            "event": f"{record.filename}:{record.lineno}",
            "message": message,
            "request_id": current_request_id(),
            "trace_id": trace_id,
            "span_id": span_id,
        }
        exc = record.exc_info
        if exc and exc[0] is not None:
            line["error_type"] = exc[0].__qualname__
        return json.dumps(line, ensure_ascii=False, separators=(",", ":"))


def _new_handler(stream: IO[str] | None) -> logging.Handler:
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _MARK, True)
    return handler


def _has_marked(logger: logging.Logger) -> bool:
    return any(getattr(h, _MARK, False) for h in logger.handlers)


def _drop_marked(logger: logging.Logger) -> None:
    for handler in [h for h in logger.handlers if getattr(h, _MARK, False)]:
        logger.removeHandler(handler)


def _checked_module(module: str) -> str:
    if not isinstance(module, str) or not _MODULE_PATTERN.match(module):
        raise ValueError("module must match ^[a-z][a-z0-9_]*$")
    return module


def set_module_log_level(module: str, level: LogLevel) -> None:
    """Set the level of `modules.<module>` and `afi.<module>`; the override survives configure_logging."""
    _checked_module(module)
    if level not in LOG_LEVELS:
        raise ValueError(f"level must be one of {', '.join(LOG_LEVELS)}")
    value = logging.getLevelName(level)
    _level_overrides[module] = value
    for name in (f"modules.{module}", f"afi.{module}"):
        logging.getLogger(name).setLevel(value)


def module_log_level(module: str) -> LogLevel:
    """The effective level of `modules.<module>`, as one of the four allowed names."""
    _checked_module(module)
    name = logging.getLevelName(logging.getLogger(f"modules.{module}").getEffectiveLevel())
    return name if name in LOG_LEVELS else "INFO"


def _apply_level_overrides() -> None:
    for module, value in tuple(_level_overrides.items()):
        logging.getLogger(f"modules.{module}").setLevel(value)
        logging.getLogger(f"afi.{module}").setLevel(value)


def configure_logging(service: str, *, level: str = "INFO", stream: IO[str] | None = None) -> None:
    """Install the JSON handler on the root logger. Idempotent."""
    global _service
    _service = service
    root = logging.getLogger()
    _drop_marked(root)
    _drop_marked(logging.getLogger("afi"))
    root.addHandler(_new_handler(stream))
    root.setLevel(logging.WARNING)
    for name in _OWN_LOGGERS:
        logging.getLogger(name).setLevel(level)
    _apply_level_overrides()
    logging.captureWarnings(False)
    if service in {"api", "voice"}:
        for name in _UVICORN:
            lg = logging.getLogger(name)
            for handler in list(lg.handlers):
                lg.removeHandler(handler)
            lg.propagate = True
        logging.getLogger("uvicorn.access").disabled = True


def get_logger(name: str) -> logging.Logger:
    afi = logging.getLogger("afi")
    if not _has_marked(logging.getLogger()) and not _has_marked(afi):
        afi.addHandler(_new_handler(None))
        afi.setLevel(logging.INFO)
    return afi.getChild(name)


@contextmanager
def timed(name: str, logger: logging.Logger | None = None) -> Iterator[dict]:
    """with timed("proc_or.monte_carlo") as t: ...  -> logs and fills t["ms"]."""
    info: dict = {}
    start = time.perf_counter()
    try:
        yield info
    finally:
        info["ms"] = round((time.perf_counter() - start) * 1000, 2)
        (logger or get_logger("telemetry")).info("%s took %.2f ms", name, info["ms"])
