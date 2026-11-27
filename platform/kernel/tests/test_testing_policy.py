import os

import pytest

from kernel.config import get_settings
from kernel.db import db_available, get_engine
from kernel.pytest_skip_gate import skip_reason, unexpected_skips
from kernel.testing import (
    NotATemporaryDatabase,
    configured_database,
    temporary_database,
    unregistered_database,
)
from sqlalchemy import text


def test_unexpected_skips_allows_only_the_marker():
    records = [
        ("a.py::real", "AFI data absent", {"afi_data", "other"}),
        ("a.py::plain", "no redis", {"integration"}),
    ]
    assert unexpected_skips(records) == [("a.py::plain", "no redis")]
    assert unexpected_skips([]) == []


def test_skip_reason_strips_prefix():
    assert skip_reason(("a.py", 3, "Skipped: no redis")) == "no redis"
    assert skip_reason("Skipped: no redis") == "no redis"
    assert skip_reason("no redis") == "no redis"


@pytest.mark.integration
def test_configured_database_refuses_an_unregistered_database():
    if not db_available():
        pytest.skip("PostgreSQL unreachable")
    before_env = os.environ.get("DATABASE_URL")
    before_url = get_settings().database_url
    with unregistered_database() as url:
        with pytest.raises(NotATemporaryDatabase):
            with configured_database(url):
                pytest.fail("the body must not run")
    assert os.environ.get("DATABASE_URL") == before_env
    assert get_settings().database_url == before_url


@pytest.mark.integration
def test_configured_database_points_settings_and_engine_at_the_temporary_database():
    if not db_available():
        pytest.skip("PostgreSQL unreachable")
    before = get_settings().database_url
    with temporary_database() as url:
        with configured_database(url):
            assert get_settings().database_url == url
            with get_engine().connect() as conn:
                name = conn.execute(text("SELECT current_database()")).scalar_one()
            assert name.startswith("afi_test_")
            assert name == url.rsplit("/", 1)[1].split("?")[0]
    assert get_settings().database_url == before
