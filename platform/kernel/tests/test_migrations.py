import os
import shutil

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from kernel.db import db_available
from kernel.migrations import KERNEL_OWNER, Owner, current, downgrade, heads, main, owners, upgrade
from kernel.testing import (
    NotATemporaryDatabase,
    guarded_engine,
    temporary_database,
    unregistered_database,
)

KERNEL = [KERNEL_OWNER]


def test_owners_discovery(tmp_path):
    for name, contract, migrations in [
        ("alpha", True, True), ("beta", True, False), ("_private", True, True), ("gamma", False, True),
    ]:
        d = tmp_path / name
        d.mkdir()
        if contract:
            (d / "contract.py").write_text("")
        if migrations:
            (d / "migrations").mkdir()
    assert [o.name for o in owners(tmp_path)] == ["kernel", "alpha"]


@pytest.mark.parametrize("name", ['bad"name', "Upper", "1abc", "a-b", ""])
def test_owner_names_are_validated(name, tmp_path):
    with pytest.raises(ValueError):
        Owner(name, tmp_path)


def test_kernel_history_has_one_head():
    assert heads(KERNEL) == {"kernel": "kernel_0001"}


def test_owner_path_with_space(tmp_path):
    versions = tmp_path / "dir with space, and comma" / "versions"
    versions.mkdir(parents=True)
    shutil.copy(KERNEL_OWNER.versions / "kernel_0001_extensions.py", versions)
    assert heads([Owner("kernel", versions)]) == {"kernel": "kernel_0001"}


def test_owner_path_with_pathsep_is_refused(tmp_path):
    with pytest.raises(ValueError):
        heads([Owner("kernel", tmp_path / f"a{os.pathsep}b")])


def _skip_without_db():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")


def _extensions(url: str) -> dict[str, str]:
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT e.extname, n.nspname FROM pg_extension e "
                "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname IN ('vector', 'postgis')"
            )).all()
        return {name: schema for name, schema in rows}
    finally:
        engine.dispose()


def _scalar(url: str, sql: str):
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            return conn.execute(text(sql)).scalar_one_or_none()
    finally:
        engine.dispose()


@pytest.mark.integration
def test_kernel_upgrade_on_empty_database():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        upgrade(owners_=KERNEL, engine=engine)
        assert _scalar(url, "SELECT 1 FROM pg_namespace WHERE nspname = 'kernel'") == 1
        assert _scalar(url, "SELECT version_num FROM kernel.alembic_version") == "kernel_0001"
        assert _extensions(url) == {"vector": "public", "postgis": "public"}
        engine.dispose()


@pytest.mark.integration
def test_upgrade_is_idempotent():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        upgrade(owners_=KERNEL, engine=engine)
        upgrade(owners_=KERNEL, engine=engine)
        assert current(owners_=KERNEL, engine=engine) == {"kernel": "kernel_0001"}
        assert _extensions(url) == {"vector": "public", "postgis": "public"}
        engine.dispose()


@pytest.mark.integration
def test_downgrade_then_upgrade():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        upgrade(owners_=KERNEL, engine=engine)
        downgrade(owners_=KERNEL, engine=engine)
        assert current(owners_=KERNEL, engine=engine) == {"kernel": None}
        assert _extensions(url) == {}
        upgrade(owners_=KERNEL, engine=engine)
        assert current(owners_=KERNEL, engine=engine) == {"kernel": "kernel_0001"}
        assert _extensions(url) == {"vector": "public", "postgis": "public"}
        engine.dispose()


@pytest.mark.integration
def test_cli_current(capsys, monkeypatch):
    _skip_without_db()
    # main() covers every discovered owner; only the kernel history is relied on here
    monkeypatch.setattr("kernel.migrations.owners", lambda *a, **k: KERNEL)
    with temporary_database() as url:
        assert main(["current", "--database-url", url]) == 0
    assert "kernel" in capsys.readouterr().out


@pytest.mark.integration
def test_guarded_downgrade_refuses_an_unregistered_database():
    _skip_without_db()
    with unregistered_database() as url:
        plain = create_engine(url, poolclass=NullPool)
        try:
            upgrade(owners_=KERNEL, engine=plain)  # a throwaway this test created; upgrade only adds
        finally:
            plain.dispose()
        guarded = guarded_engine(url)
        with pytest.raises(NotATemporaryDatabase):
            downgrade(engine=guarded, owners_=KERNEL)
        guarded.dispose()
        assert _scalar(url, "SELECT version_num FROM kernel.alembic_version") == "kernel_0001"
        assert _extensions(url) == {"vector": "public", "postgis": "public"}
