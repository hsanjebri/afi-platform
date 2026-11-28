import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import pytest
from celery import Celery

from app import healthcheck
from kernel.config import get_settings
from kernel.testing import redis_available


class _Handler(BaseHTTPRequestHandler):
    status = 200
    delay = 0.0

    def do_GET(self):
        time.sleep(self.delay)
        try:
            self.send_response(self.status)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
        except OSError:
            pass

    def log_message(self, *args):
        pass


@pytest.fixture
def stub():
    servers = []

    def start(status=200, delay=0.0):
        handler = type("H", (_Handler,), {"status": status, "delay": delay})
        server = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}/ready"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def stalled_server():
    """Accepts connections and never writes."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    held = []
    stop = threading.Event()

    def accept():
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                held.append(listener.accept()[0])
            except OSError:
                pass

    threading.Thread(target=accept, daemon=True).start()
    yield listener.getsockname()[1]
    stop.set()
    for conn in held:
        conn.close()
    listener.close()


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_http_200_is_healthy(stub):
    assert healthcheck.check_http(stub(200), 2.0) is True


def test_http_503_is_unhealthy(stub):
    assert healthcheck.check_http(stub(503), 2.0) is False


def test_closed_port_is_unhealthy():
    assert healthcheck.check_http(f"http://127.0.0.1:{_closed_port()}/ready", 2.0) is False


def test_slow_answer_is_unhealthy_within_bound(stub):
    url = stub(200, delay=5.0)
    started = time.monotonic()
    assert healthcheck.check_http(url, 1.0) is False
    assert time.monotonic() - started < 3


@pytest.fixture
def live_worker():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")
    from celery.contrib.testing.worker import start_worker
    url = get_settings().redis_url
    queue = f"afi_test_{uuid4().hex}"
    app = Celery(f"afi_test_{uuid4().hex[:8]}", broker=url, backend=url, set_as_current=False)
    app.conf.task_default_queue = queue
    app.conf.broker_transport_options = {"global_keyprefix": ""}

    @app.task(name="platform.ping")
    def ping():
        return "pong"

    with start_worker(app, perform_ping_check=False, queues=[queue], pool="solo", loglevel="ERROR") as worker:
        yield app, url, queue, worker.hostname


@pytest.mark.redis
def test_round_trip_passes_with_live_worker(live_worker):
    _, url, queue, _ = live_worker
    assert healthcheck.round_trip(url, queue=queue) is True


@pytest.mark.redis
def test_round_trip_fails_after_consumer_cancelled_while_control_ping_answers(live_worker):
    app, url, queue, hostname = live_worker
    assert healthcheck.round_trip(url, queue=queue) is True
    app.control.cancel_consumer(queue, destination=[hostname], reply=True)
    assert app.control.ping(destination=[hostname], timeout=3)
    started = time.monotonic()
    assert healthcheck.round_trip(url, queue=queue) is False
    assert time.monotonic() - started < 9


@pytest.mark.redis
def test_round_trip_without_worker_is_false_within_bound():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")
    started = time.monotonic()
    assert healthcheck.round_trip(get_settings().redis_url, queue=f"afi_test_{uuid4().hex}") is False
    assert time.monotonic() - started < 9


def test_stalled_broker_fails_within_bound(stalled_server):
    started = time.monotonic()
    assert healthcheck.round_trip(f"redis://127.0.0.1:{stalled_server}/0") is False
    assert time.monotonic() - started < 9


def test_stalled_database_check_fails_within_bound(stalled_server):
    started = time.monotonic()
    url = f"postgresql+psycopg://afi:secret@127.0.0.1:{stalled_server}/afi"
    assert healthcheck.check_database(url) is False
    assert time.monotonic() - started < 4


def test_output_never_contains_url_or_password(stub, stalled_server, monkeypatch, capsys):
    monkeypatch.setenv("REDIS_URL", f"redis://:s3cretpw@127.0.0.1:{_closed_port()}/0")
    monkeypatch.setenv("DATABASE_URL", f"postgresql+psycopg://afi:s3cretpw@127.0.0.1:{_closed_port()}/afi")
    get_settings.cache_clear()
    try:
        bad = f"http://127.0.0.1:{_closed_port()}/ready"
        assert healthcheck.main(["api", "--url", bad]) == 1
        assert healthcheck.main(["voice", "--url", bad]) == 1
        assert healthcheck.main(["voice", "--url", stub(200)]) == 1  # http fine, Redis down
        assert healthcheck.main(["worker"]) == 1
        assert healthcheck.main(["api", "--url", stub(200)]) == 0
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert "s3cretpw" not in out and "127.0.0.1" not in out and "://" not in out
    assert set(out.split("\n")) <= {"", "ok", "unhealthy: http", "unhealthy: redis", "unhealthy: worker",
                                    "unhealthy: database"}
    assert out.count("ok") == 1


def test_api_requires_ready_not_just_any_answer(stub):
    assert healthcheck.main(["api", "--url", stub(503)]) == 1


class _PathHandler(BaseHTTPRequestHandler):
    """/ready answers `ready_status`, /health answers 200; a 3xx from /ready points at /health."""
    ready_status = 503

    def do_GET(self):
        try:
            if self.path == "/health":
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")
            elif self.path == "/ready" and 300 <= self.ready_status < 400:
                self.send_response(self.ready_status)
                self.send_header("Location", "/health")
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif self.path == "/ready":
                self.send_response(self.ready_status)
                if self.ready_status == 204:
                    self.end_headers()
                else:
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"{}")
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
        except OSError:
            pass

    def log_message(self, *args):
        pass


@pytest.fixture
def path_stub(monkeypatch):
    """The command's own default URL, with only the host and port replaced by a stub's."""
    servers = []

    def start(ready_status):
        handler = type("H", (_PathHandler,), {"ready_status": ready_status})
        server = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        parts = urlsplit(healthcheck.API_URL)
        assert parts.path == "/ready"
        monkeypatch.setattr(healthcheck, "API_URL", urlunsplit(parts._replace(netloc=f"127.0.0.1:{server.server_port}")))

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_api_command_uses_ready_not_health(path_stub, capsys):
    path_stub(503)  # /health answers 200 on the same server
    assert healthcheck.main(["api"]) == 1
    assert capsys.readouterr().out == "unhealthy: http\n"


def test_api_command_is_healthy_when_ready_answers_200(path_stub, capsys):
    path_stub(200)
    assert healthcheck.main(["api"]) == 0
    assert capsys.readouterr().out == "ok\n"


@pytest.mark.parametrize("status", [204, 301, 302, 307])
def test_api_command_accepts_only_a_plain_200(path_stub, status):
    path_stub(status)  # a redirect leads to /health, which answers 200
    assert healthcheck.main(["api"]) == 1


def test_worker_command_fails_on_the_database_even_when_the_round_trip_succeeds(monkeypatch, capsys):
    monkeypatch.setattr(healthcheck, "round_trip", lambda *args, **kwargs: True)
    monkeypatch.setattr(healthcheck, "check_database", lambda *args, **kwargs: False)
    assert healthcheck.main(["worker"]) == 1
    assert capsys.readouterr().out == "unhealthy: database\n"


def test_worker_command_is_healthy_when_both_checks_pass(monkeypatch, capsys):
    monkeypatch.setattr(healthcheck, "round_trip", lambda *args, **kwargs: True)
    monkeypatch.setattr(healthcheck, "check_database", lambda *args, **kwargs: True)
    assert healthcheck.main(["worker"]) == 0
    assert capsys.readouterr().out == "ok\n"
