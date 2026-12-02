"""Where the Langfuse export may connect (#20): nowhere when disabled, only the configured origin otherwise."""
import pytest

from modules.inference import trace_export
from modules.inference.contract import export_traces
from modules.inference.tests.netaudit import NetworkAudit
from modules.inference.tests.trace_export_helpers import NOW, FakeLangfuse, add_call, enable
from modules.inference.tests.trace_helpers import migrated  # noqa: F401 - fixture
from modules.inference.trace_transport import TransportError

pytestmark = pytest.mark.integration


def test_disabled_opens_no_connection_at_all(migrated, monkeypatch):
    from kernel.config import Settings, TraceSettings
    monkeypatch.setattr(trace_export, "get_settings", lambda: Settings(_env_file=None, trace=TraceSettings(
        _env_file=None)))
    add_call(migrated)
    with NetworkAudit() as audit:
        report = export_traces(now=NOW)
    assert audit.events == [] and (report.exported, report.skipped) == (0, 0)


def test_transport_refuses_anything_but_the_public_api_path_of_its_own_host(monkeypatch):
    with FakeLangfuse() as lf:
        transport = lf.transport()
        for target in ("http://evil.example/api/public/ingestion", "//evil.example/api/public/ingestion",
                       "/api/internal/x", "/api/public/../admin", "api/public/ingestion", "/"):
            assert not transport.allows(target), target
            with pytest.raises(TransportError) as err:
                transport.post_json(target, b"{}")
            assert err.value.kind == "refused"
        assert transport.allows("/api/public/ingestion")
    assert lf.requests == []


def test_a_redirect_is_not_followed(migrated, monkeypatch):
    enable(monkeypatch)
    add_call(migrated)
    with FakeLangfuse() as lf, FakeLangfuse() as other:
        lf.status = 302
        report = trace_export.export_traces(now=NOW, transport=lf.transport(), engine=migrated)
    assert report.exported == 0 and other.requests == []


def test_the_export_connects_only_to_the_configured_host(migrated, monkeypatch):
    enable(monkeypatch)
    add_call(migrated)
    with FakeLangfuse() as lf, NetworkAudit() as audit:
        trace_export.export_traces(now=NOW, transport=lf.transport(), engine=migrated)
    hosts = {e.address for e in audit.events if e.event == "socket.connect"}
    assert hosts == {("127.0.0.1", lf.server.port)}
