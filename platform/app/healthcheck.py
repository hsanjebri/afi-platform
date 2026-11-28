"""Container health check: `python -m app.healthcheck {api|voice|worker} [--url URL]`.

Exits 0 when healthy and 1 otherwise, printing `ok` or `unhealthy: <http|redis|database|worker>`: never a URL,
a host or an exception text. Every path is bounded in time and fails closed. The worker check proves that a
task is consumed (a no-op task sent and its result awaited); a Celery control ping would still answer after
task consumption was cancelled.
"""
import argparse
import threading
import urllib.request
from collections.abc import Callable

from celery import Celery
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from kernel.config import get_settings

API_URL = "http://127.0.0.1:8000/ready"
VOICE_URL = "http://127.0.0.1:8001/health"
SOCKET_S = 2


def check_http(url: str, timeout: float) -> bool:
    """True only when the URL answers 200 within `timeout` seconds (redirects are not followed)."""
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    try:
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(url, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def check_redis(url: str | None = None) -> bool:
    """PING with 1 s socket and connect timeouts."""
    try:
        import redis
        client = redis.Redis.from_url(url or get_settings().redis_url, socket_timeout=1,
                                      socket_connect_timeout=1, retry_on_timeout=False)
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        return False


def _database_select(url: str) -> bool:
    engine = create_engine(url, poolclass=NullPool, connect_args={
        "connect_timeout": SOCKET_S,
        "options": "-c statement_timeout=2000 -c lock_timeout=1000",
    })
    try:
        with engine.connect() as connection:
            return connection.execute(text("SELECT 1")).scalar() == 1
    finally:
        engine.dispose()


def _bounded(work: Callable[[], bool], total: float) -> bool:
    """Run `work` in a daemon thread; not finished within `total` seconds, or any exception, is False."""
    outcome: list[bool] = []

    def run() -> None:
        try:
            outcome.append(bool(work()))
        except Exception:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(total)
    return not thread.is_alive() and outcome == [True]


def check_database(url: str | None = None, total: float = 3.5) -> bool:
    """`SELECT 1` on a short-lived connection: 2 s to connect, 2 s per statement, 1 s per lock wait."""
    try:
        target = url or get_settings().database_url
    except Exception:
        return False
    return _bounded(lambda: _database_select(target), total)


def probe_app(broker_url: str) -> Celery:
    """A Celery app of its own with explicit timeouts and no retries; never the worker's app."""
    app = Celery("afi_healthcheck", broker=broker_url, backend=broker_url)
    app.conf.update(
        redis_socket_timeout=SOCKET_S,
        redis_socket_connect_timeout=SOCKET_S,
        broker_connection_timeout=SOCKET_S,
        broker_connection_retry=False,
        broker_connection_retry_on_startup=False,
        broker_transport_options={"socket_timeout": SOCKET_S, "socket_connect_timeout": SOCKET_S, "max_retries": 0},
        result_backend_transport_options={"socket_timeout": SOCKET_S, "socket_connect_timeout": SOCKET_S},
    )
    return app


def round_trip(broker_url: str, queue: str = "celery", wait: float = 5.0, total: float = 8.0) -> bool:
    """Send `platform.ping` on `queue` and await "pong"; sending, waiting and cleanup share `total` seconds."""
    def work() -> bool:
        app = probe_app(broker_url)
        result = None
        try:
            result = app.send_task("platform.ping", queue=queue, retry=False, expires=wait)
            return result.get(timeout=wait) == "pong"
        finally:
            if result is not None:
                try:
                    result.forget()
                except Exception:
                    pass
            try:
                app.close()
            except Exception:
                pass

    return _bounded(work, total)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.healthcheck")
    parser.add_argument("target", choices=["api", "voice", "worker"])
    parser.add_argument("--url", default=None)
    args = parser.parse_args(argv)
    failed = ""
    try:
        if args.target == "api":
            if not check_http(args.url or API_URL, 8.0):
                failed = "http"
        elif args.target == "voice":
            if not check_http(args.url or VOICE_URL, 3.0):
                failed = "http"
            elif not check_redis():
                failed = "redis"
        else:
            if not round_trip(get_settings().redis_url):
                failed = "worker"
            elif not check_database():
                failed = "database"
    except Exception:
        failed = {"api": "http", "voice": "http", "worker": "worker"}[args.target]
    if failed:
        print(f"unhealthy: {failed}", flush=True)
        return 1
    print("ok", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
