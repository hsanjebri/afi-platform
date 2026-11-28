import pytest
from pydantic import ValidationError

from modules.dalila_widget.settings import DalilaWidgetSettings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("DEFAULT_RATE_LIMIT", "LEGACY_ORIGIN_RATE_LIMIT"):
        monkeypatch.delenv(f"DALILA_WIDGET_{name}", raising=False)


def build(**kw):
    # _env_file=None: the repo-root .env must not leak into the test
    return DalilaWidgetSettings(_env_file=None, **kw)


def test_rate_limit_defaults():
    settings = build()
    assert settings.default_rate_limit == 30
    assert settings.legacy_origin_rate_limit == 10


def test_blank_env_value_means_default(monkeypatch):
    monkeypatch.setenv("DALILA_WIDGET_DEFAULT_RATE_LIMIT", "")
    monkeypatch.setenv("DALILA_WIDGET_LEGACY_ORIGIN_RATE_LIMIT", "")
    assert build().default_rate_limit == 30 and build().legacy_origin_rate_limit == 10


@pytest.mark.parametrize("field", ["default_rate_limit", "legacy_origin_rate_limit"])
@pytest.mark.parametrize("value, ok", [(0, False), (1, True), (600, True), (601, False)])
def test_rate_limit_boundaries(field, value, ok):
    if ok:
        assert getattr(build(**{field: value}), field) == value
    else:
        with pytest.raises(ValidationError):
            build(**{field: value})


@pytest.mark.parametrize("name", ["DEFAULT_RATE_LIMIT", "LEGACY_ORIGIN_RATE_LIMIT"])
@pytest.mark.parametrize("value, ok", [("0", False), ("1", True), ("600", True), ("601", False)])
def test_rate_limit_boundaries_from_environment(monkeypatch, name, value, ok):
    monkeypatch.setenv(f"DALILA_WIDGET_{name}", value)
    if ok:
        assert getattr(build(), name.lower()) == int(value)
    else:
        with pytest.raises(ValidationError):
            build()
