import os
from unittest import mock

import pytest
from pydantic import ValidationError

from kernel.config import REPO_ROOT
from modules.proc_watch.settings import WatchSettings, get_watch_settings

FIELDS = ("enabled", "listing_url", "page_param", "max_pages", "run_seconds", "fetch_seconds",
          "read_seconds", "page_bytes", "stale_hours", "summary_seconds", "max_summaries", "store")


@pytest.fixture(autouse=True)
def clean_env():
    # the helpers below write os.environ directly: the whole environment is restored afterwards, and the cached
    # settings are dropped on both sides so no other test sees a value written here
    get_watch_settings.cache_clear()
    with mock.patch.dict(os.environ):
        for name in list(os.environ):
            if name.startswith("WATCH_"):
                del os.environ[name]
        yield
    get_watch_settings.cache_clear()


def build(**env):
    for name, value in env.items():
        os.environ["WATCH_" + name.upper()] = str(value)
    return WatchSettings(_env_file=None)


def test_defaults_are_off_and_bounded():
    s = build()
    assert s.enabled is False
    assert s.listing_url is None and s.allowed_host is None
    assert (s.page_param, s.max_pages, s.run_seconds, s.fetch_seconds, s.read_seconds) == ("page", 3, 120, 20, 10)
    assert (s.page_bytes, s.stale_hours, s.store) == (2_000_000, 36, "db")
    assert get_watch_settings() is get_watch_settings()


@pytest.mark.parametrize("url", [
    "http://portal.example/list", "ftp://portal.example/list", "//portal.example/list", "portal.example/list",
    "https://", "https:///list", "https://user@portal.example/list", "https://user:pw@portal.example/list",
    "https://portal.example/list?x=1", "https://portal.example/list?", "https://portal.example/list#top",
    "https://portal.example/list#", "https://portal.example:abc/list",
])
def test_listing_url_must_be_https_without_userinfo(url):
    with pytest.raises(ValidationError):
        build(listing_url=url)


def test_listing_url_accepted_and_host_derived_from_it_alone():
    s = build(listing_url="  https://Portail.Invalid:8443/fr/avis  ")
    assert s.listing_url == "https://Portail.Invalid:8443/fr/avis"
    assert s.allowed_host == "portail.invalid"
    assert build(listing_url="https://other.example/").allowed_host == "other.example"


def test_blank_settings_mean_unset(monkeypatch):
    defaults = WatchSettings(_env_file=None).model_dump()
    for field in FIELDS:
        monkeypatch.setenv("WATCH_" + field.upper(), "")
    monkeypatch.setenv("WATCH_LISTING_URL", "   ")
    s = WatchSettings(_env_file=None)
    assert s.listing_url is None and s.allowed_host is None
    assert s.model_dump() == defaults


def accepted(**env):
    for name in list(os.environ):
        if name.startswith("WATCH_"):
            del os.environ[name]
    return build(**env)


def test_bounds():
    for bad in (0, 21):
        with pytest.raises(ValidationError):
            accepted(max_pages=bad)
    assert accepted(max_pages=1).max_pages == 1 and accepted(max_pages=20).max_pages == 20
    with pytest.raises(ValidationError):
        accepted(page_bytes=9_999)
    assert accepted(page_bytes=10_000).page_bytes == 10_000
    assert accepted(run_seconds=900).run_seconds == 900
    with pytest.raises(ValidationError):
        accepted(run_seconds=900.01)
    with pytest.raises(ValidationError):
        accepted(run_seconds=0)
    # per-read limit: positive, bounded by the per-page budget
    assert accepted(fetch_seconds=20, read_seconds=20).read_seconds == 20
    with pytest.raises(ValidationError):
        accepted(fetch_seconds=20, read_seconds=20.01)
    with pytest.raises(ValidationError):
        accepted(read_seconds=0)
    with pytest.raises(ValidationError):
        accepted(fetch_seconds=60.01, read_seconds=5)
    with pytest.raises(ValidationError):
        accepted(stale_hours=0)
    with pytest.raises(ValidationError):
        accepted(page_param="Page")
    with pytest.raises(ValidationError):
        accepted(store="redis")


def test_summary_settings_defaults_and_bounds(monkeypatch):
    s = build()
    assert s.summary_seconds == 20 and s.max_summaries == 20
    for bad in (0, 61):
        with pytest.raises(ValidationError):
            accepted(summary_seconds=bad)
    assert accepted(summary_seconds=1).summary_seconds == 1 and accepted(summary_seconds=60).summary_seconds == 60
    with pytest.raises(ValidationError):
        accepted(max_summaries=201)
    with pytest.raises(ValidationError):
        accepted(max_summaries=-1)
    assert accepted(max_summaries=0).max_summaries == 0 and accepted(max_summaries=200).max_summaries == 200
    monkeypatch.setenv("WATCH_SUMMARY_SECONDS", "")
    monkeypatch.setenv("WATCH_MAX_SUMMARIES", "")
    s = WatchSettings(_env_file=None)
    assert s.summary_seconds == 20 and s.max_summaries == 20


def test_conftest_keeps_the_watch_off():
    source = (REPO_ROOT / "platform" / "conftest.py").read_text(encoding="utf-8")
    assert 'os.environ["WATCH_STORE"] = "memory"' in source
    assert 'os.environ["WATCH_ENABLED"] = "false"' in source
    assert 'os.environ["WATCH_MAX_SUMMARIES"] = "0"' in source
