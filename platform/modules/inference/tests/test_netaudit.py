import socket
import threading

from modules.inference.tests.netaudit import NetworkAudit


def _listener():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    return srv


def test_records_connect_with_thread_and_address():
    srv = _listener()
    port = srv.getsockname()[1]
    seen: dict[str, int] = {}
    try:
        with NetworkAudit() as audit:
            def worker():
                seen["tid"] = threading.get_ident()
                socket.create_connection(("127.0.0.1", port), timeout=2).close()

            t = threading.Thread(target=worker)
            t.start()
            t.join()
        hits = audit.connects_to(port)
        assert len(hits) == 1
        assert hits[0].event == "socket.connect"
        assert hits[0].address == ("127.0.0.1", port)
        assert hits[0].thread_id == seen["tid"]
        assert audit.on_thread(seen["tid"])
        assert not audit.on_thread(threading.get_ident())
        assert audit.connects_to(port + 1) == []
        assert any(e.event == "socket.getaddrinfo" for e in audit.events)
    finally:
        srv.close()


def test_records_nothing_outside_the_block():
    srv = _listener()
    port = srv.getsockname()[1]
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()  # before
        with NetworkAudit() as audit:
            x = sum(range(10))  # no network
            assert x == 45
        audit.assert_no_network()
        socket.create_connection(("127.0.0.1", port), timeout=2).close()  # after
        assert audit.events == []
        assert audit.connects_to(port) == []
    finally:
        srv.close()
