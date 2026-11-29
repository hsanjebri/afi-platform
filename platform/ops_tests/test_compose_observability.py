"""Docker-free checks of the telemetry defaults in docker-compose.yml and .env.example."""

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
VARIABLES = ("AFI_LOG_LEVEL", "AFI_TELEMETRY_TRACES", "AFI_TELEMETRY_METRICS", "OTEL_EXPORTER_OTLP_ENDPOINT", "JAEGER_UI_HOST_PORT")


def platform_env() -> dict:
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    return compose["x-platform"]["environment"]


def test_observability_is_opt_in():
    env = platform_env()
    assert env["AFI_TELEMETRY_TRACES"] == "${AFI_TELEMETRY_TRACES:-none}"
    assert env["AFI_TELEMETRY_METRICS"] == "${AFI_TELEMETRY_METRICS:-none}"
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    assert compose["services"]["jaeger"]["profiles"] == ["observability"]


def test_otlp_endpoint_default_targets_jaeger():
    assert platform_env()["OTEL_EXPORTER_OTLP_ENDPOINT"] == "${OTEL_EXPORTER_OTLP_ENDPOINT:-http://jaeger:4318}"


def test_env_example_lists_telemetry_variables():
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    for name in VARIABLES:
        assert re.search(rf"^# {name}=.+$", text, flags=re.M), name
    assert "# AFI_TELEMETRY_TRACES=none" in text and "# AFI_TELEMETRY_METRICS=none" in text
    assert not re.search(r"^(AFI_TELEMETRY_\w+|OTEL_\w+)=", text, flags=re.M)
