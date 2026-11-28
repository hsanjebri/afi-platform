"""HermiT consistency check run in a child process, so a hang or a crash cannot take the caller down."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from rdflib import Graph

from modules.dalila_ontology.contract import ConsistencyReport, ReasonerUnavailable

_DEFAULT_CHILD = [sys.executable, "-m", "modules.dalila_ontology.reasoner_child"]


def _kill_group(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def check_consistency(
    graph: Graph,
    *,
    timeout_s: float,
    memory_mb: int,
    child_argv: list[str] | None = None,
) -> ConsistencyReport:
    """Ask HermiT whether the graph is consistent; any failure to answer is ReasonerUnavailable."""
    if child_argv is None and shutil.which("java") is None:
        raise ReasonerUnavailable("java_missing")
    argv = list(child_argv) if child_argv is not None else list(_DEFAULT_CHILD)
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "graph.nt"
        path.write_bytes(graph.serialize(format="nt", encoding="utf-8"))
        try:
            proc = subprocess.Popen(
                [*argv, str(path), str(memory_mb)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            raise ReasonerUnavailable("crashed") from exc
        try:
            out, _ = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            _kill_group(proc)
            proc.communicate()
            raise ReasonerUnavailable("timeout") from exc
        finally:
            _kill_group(proc)
    if proc.returncode != 0:
        raise ReasonerUnavailable("crashed")
    try:
        answer = json.loads(out)
    except ValueError as exc:
        raise ReasonerUnavailable("crashed") from exc
    if answer not in ({"consistent": True}, {"consistent": False}) or not isinstance(
        answer.get("consistent"), bool
    ):
        raise ReasonerUnavailable("crashed")
    return ConsistencyReport(
        consistent=answer["consistent"],
        reasoner="hermit",
        seconds=round(time.monotonic() - started, 3),
    )
