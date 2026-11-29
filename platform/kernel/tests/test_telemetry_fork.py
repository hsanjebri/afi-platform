"""A forked process (a Celery pool child) must configure telemetry and trace without blocking."""
import subprocess
import sys
import textwrap
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[2]

CHILD_PROGRAM = textwrap.dedent("""
    import faulthandler, os, sys
    from kernel.telemetry import configure_telemetry, get_logger, operation_span
    import concurrent.futures.thread  # a later import, as a worker's own imports do

    configure_telemetry("worker")
    pid = os.fork()
    if pid == 0:
        faulthandler.dump_traceback_later(30, exit=True)  # a blocked child ends itself
        code = 1
        try:
            configure_telemetry("worker")
            get_logger("fork_check").info("child started")
            with operation_span("fork check"):
                pass
            code = 0
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    sys.exit(os.waitstatus_to_exitcode(status))
""")


def test_forked_child_configures_and_traces_without_blocking():
    # a fresh interpreter: at-fork hooks run in registration order, so the import order matters
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); exec(sys.argv[2])",
         str(PLATFORM), CHILD_PROGRAM],
        cwd=PLATFORM, capture_output=True, timeout=90,
    )
    assert result.returncode == 0
