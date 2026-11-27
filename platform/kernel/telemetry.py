"""Logging and timing helpers shared by every module (OpenTelemetry can plug in here later)."""
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager

_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def get_logger(name: str) -> logging.Logger:
    root = logging.getLogger("afi")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    return root.getChild(name)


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
