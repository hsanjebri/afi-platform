import pytest
from pydantic import ValidationError

from kernel.config import REPO_ROOT, InferenceSettings, Settings

FAKE_KEY = "fake-key-not-real-1234"
ENV_NAMES = (
    "LUNAROUTE_API_KEY", "LUNAROUTE_BASE_URL", "OLLAMA_BASE_URL",
    "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL",
)


@pytest.fixture
def env(monkeypatch):
    import os
    for name in [k for k in os.environ if k.startswith("INFERENCE_")] + list(ENV_NAMES):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(InferenceSettings.model_config, "env_file", None)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    return monkeypatch


def load() -> InferenceSettings:
    return Settings(_env_file=None).inference


def test_key_is_secret_and_absent_from_repr_and_dump(env):
    env.setenv("LUNAROUTE_API_KEY", FAKE_KEY)
    s = load()
    assert s.lunaroute_api_key is not None
    assert s.lunaroute_api_key.get_secret_value() == FAKE_KEY
    top = Settings(_env_file=None)
    for text in (repr(s), str(s), repr(top), str(top), repr(s.model_dump()), repr(top.model_dump()),
                 s.model_dump_json(), top.model_dump_json()):
        assert FAKE_KEY not in text


def test_key_never_appears_in_validation_errors(env):
    env.setenv("LUNAROUTE_API_KEY", FAKE_KEY)
    env.setenv("INFERENCE_LIVE_CALL_S", "-1")
    with pytest.raises(ValidationError) as exc:
        load()
    assert FAKE_KEY not in str(exc.value)


def test_empty_values_count_as_absent(env):
    for name in (*ENV_NAMES, "INFERENCE_REGISTRY_FILE"):
        env.setenv(name, "")
    s = load()
    assert s.lunaroute_api_key is None
    assert s.lunaroute_base_url is None
    assert s.ollama_base_url is None
    assert s.anthropic_api_key is None
    assert s.anthropic_base_url is None
    assert s.openai_api_key is None
    assert s.openai_base_url is None
    assert s.registry_file is None
    # the values copied from .env.example parse
    template = REPO_ROOT / ".env.example"
    if template.is_file():
        values = {}
        for line in template.read_text().splitlines():
            name, sep, value = line.partition("=")
            if sep and name in (*ENV_NAMES, "INFERENCE_LOCAL_HOSTS"):
                values[name] = value
        assert set(values) == {*ENV_NAMES, "INFERENCE_LOCAL_HOSTS"}
    else:
        # the platform image does not ship the repository's template: same names, empty values
        values = dict.fromkeys((*ENV_NAMES, "INFERENCE_LOCAL_HOSTS"), "")
    for name, value in values.items():
        env.setenv(name, value)
    s = load()
    assert s.lunaroute_api_key is None and s.lunaroute_base_url is None and s.ollama_base_url is None
    assert s.anthropic_api_key is None and s.anthropic_base_url is None
    assert s.openai_api_key is None and s.openai_base_url is None
    assert s.local_host_names == ()


@pytest.mark.parametrize("bad", [
    "https://user:pw@host.example/v1", "https://user@host.example", "https://host.example/v1?x=1",
    "https://host.example/v1#frag", "ftp://host.example", "file:///etc/passwd", "host.example/v1",
    "https://", "https://host.example:notaport",
])
def test_base_url_rejects_userinfo_query_fragment_and_other_schemes(env, bad):
    for name in ("LUNAROUTE_BASE_URL", "OLLAMA_BASE_URL", "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL"):
        env.setenv(name, bad)
        with pytest.raises(ValidationError) as exc:
            load()
        assert "pw" not in str(exc.value)
        env.delenv(name)


def test_http_urls_are_accepted_by_settings(env):
    # scheme and host are not coupled here: the refusal happens at call time
    env.setenv("LUNAROUTE_BASE_URL", "http://gateway.example.test/v1")
    env.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    s = load()
    assert s.lunaroute_base_url == "http://gateway.example.test/v1"
    assert s.ollama_base_url == "http://127.0.0.1:11434"


def test_anthropic_and_openai_base_urls_are_accepted(env):
    env.setenv("ANTHROPIC_BASE_URL", "https://anthropic.example.test")
    env.setenv("OPENAI_BASE_URL", "https://openai.example.test/v1")
    s = load()
    assert s.anthropic_base_url == "https://anthropic.example.test"
    assert s.openai_base_url == "https://openai.example.test/v1"


@pytest.mark.parametrize("name,attr", [
    ("ANTHROPIC_API_KEY", "anthropic_api_key"), ("OPENAI_API_KEY", "openai_api_key")])
def test_anthropic_and_openai_keys_are_secret_and_absent_from_repr_and_dump(env, name, attr):
    env.setenv(name, FAKE_KEY)
    s = load()
    key = getattr(s, attr)
    assert key is not None and key.get_secret_value() == FAKE_KEY
    top = Settings(_env_file=None)
    for text in (repr(s), str(s), repr(top), str(top), repr(s.model_dump()), repr(top.model_dump()),
                 s.model_dump_json(), top.model_dump_json()):
        assert FAKE_KEY not in text


def test_unprefixed_anthropic_and_openai_aliases(env):
    # the documented names carry no INFERENCE_ prefix (same as LUNAROUTE_*)
    env.setenv("ANTHROPIC_BASE_URL", "https://anthropic.example.test")
    env.setenv("OPENAI_API_KEY", FAKE_KEY)
    s = load()
    assert s.anthropic_base_url == "https://anthropic.example.test"
    assert s.openai_api_key is not None and s.openai_api_key.get_secret_value() == FAKE_KEY
    assert s.anthropic_api_key is None and s.openai_base_url is None


def test_local_hosts_parse_from_commas(env):
    assert load().local_host_names == ()
    env.setenv("INFERENCE_LOCAL_HOSTS", " Models , llm. ,")
    assert load().local_host_names == ("models", "llm")


def test_attempt_deadline_cannot_exceed_call_deadline(env):
    env.setenv("INFERENCE_LIVE_ATTEMPT_S", "61")
    with pytest.raises(ValidationError):
        load()
    env.setenv("INFERENCE_LIVE_ATTEMPT_S", "60")
    assert load().live_attempt_s == 60
    env.delenv("INFERENCE_LIVE_ATTEMPT_S")
    env.setenv("INFERENCE_BACKGROUND_ATTEMPT_S", "601")
    with pytest.raises(ValidationError):
        load()


def test_durations_and_attempts_are_bounded(env):
    for name, bad in (("INFERENCE_LIVE_READ_S", "0"), ("INFERENCE_BACKGROUND_MAX_ATTEMPTS", "0")):
        env.setenv(name, bad)
        with pytest.raises(ValidationError):
            load()
        env.delenv(name)


def test_defaults(env):
    s = load()
    assert (s.live_connect_s, s.live_read_s, s.live_attempt_s, s.live_call_s, s.live_max_attempts, s.live_backoff_s) == (3, 20, 25, 60, 2, 0.25)
    assert (s.background_connect_s, s.background_read_s, s.background_attempt_s, s.background_call_s,
            s.background_max_attempts, s.background_backoff_s) == (5, 90, 120, 600, 3, 2.0)
    assert (s.cache_enabled, s.cache_ttl_s, s.cache_timeout_s, s.cache_breaker_s) == (True, 86400, 0.2, 30.0)
    assert (s.meter, s.meter_queue_max, s.meter_flush_interval_s, s.meter_statement_timeout_ms) == ("sql", 10000, 1.0, 2000)
    assert s.allow_fake is False


def test_default_registry_path_points_at_the_shipped_file(env):
    s = load()
    assert s.registry_path == REPO_ROOT / "platform/modules/inference/registry.yaml"
    env.setenv("INFERENCE_REGISTRY_FILE", "some/other.yaml")
    assert load().registry_path == REPO_ROOT / "some/other.yaml"


def test_guards_settings_defaults_and_env(env):
    s = load()
    assert (s.guards_timeout_s, s.guards_breaker_s, s.guards_workers) == (2.0, 30.0, 4)
    env.setenv("INFERENCE_GUARDS_TIMEOUT_S", "0.5")
    env.setenv("INFERENCE_GUARDS_BREAKER_S", "0")
    env.setenv("INFERENCE_GUARDS_WORKERS", "1")
    s = load()
    assert (s.guards_timeout_s, s.guards_breaker_s, s.guards_workers) == (0.5, 0.0, 1)
    env.setenv("INFERENCE_GUARDS_WORKERS", "0")
    with pytest.raises(ValidationError):
        load()
    env.setenv("INFERENCE_GUARDS_WORKERS", "33")
    with pytest.raises(ValidationError):
        load()
    env.setenv("INFERENCE_GUARDS_WORKERS", "1")
    env.setenv("INFERENCE_GUARDS_TIMEOUT_S", "0")
    with pytest.raises(ValidationError):
        load()


def test_concurrency_defaults_and_bounds(env):
    s = load()
    assert (s.backend_concurrency, s.backend_concurrency_overrides) == (0, {})
    assert (s.queue_wait_max_s, s.background_hold_max_s) == (5, 30)
    env.setenv("INFERENCE_BACKEND_CONCURRENCY", "1")
    env.setenv("INFERENCE_BACKEND_CONCURRENCY_OVERRIDES", '{"ollama": 1, "lunaroute": 4}')
    s = load()
    assert s.backend_concurrency == 1 and s.backend_concurrency_overrides == {"ollama": 1, "lunaroute": 4}
    for name, bad in (("INFERENCE_BACKEND_CONCURRENCY", "-1"), ("INFERENCE_QUEUE_WAIT_MAX_S", "0"),
                      ("INFERENCE_BACKGROUND_HOLD_MAX_S", "0"),
                      ("INFERENCE_BACKEND_CONCURRENCY_OVERRIDES", '{"ollama": 0}')):
        env.setenv(name, bad)
        with pytest.raises(ValidationError):
            load()
        env.delenv(name)
