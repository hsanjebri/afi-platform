"""Migration runner: one Alembic history per owner (the kernel and each module), one command for all.

Owners are found by path, never by import, so the kernel depends on no module. Each owner's tables and
its `alembic_version` table live in a PostgreSQL schema named like the owner. Run with
`python -m kernel.migrations upgrade|downgrade|current`.
"""
import argparse
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from kernel.config import get_settings

OWNER_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class Owner:
    name: str
    versions: Path

    def __post_init__(self):
        if not OWNER_NAME.match(self.name):
            raise ValueError(f"invalid migration owner name: {self.name!r}")


MODULES_DIR = Path(__file__).resolve().parents[2] / "modules"
KERNEL_OWNER = Owner("kernel", Path(__file__).parent / "versions")


def owners(modules_dir: Path = MODULES_DIR) -> list[Owner]:
    """The kernel first, then every module directory that has contract.py and migrations/, by name."""
    found = [
        Owner(d.name, d / "migrations")
        for d in sorted(modules_dir.iterdir(), key=lambda p: p.name)
        if d.is_dir() and not d.name.startswith(("_", "."))
        and (d / "contract.py").is_file() and (d / "migrations").is_dir()
    ]
    return [KERNEL_OWNER, *found]


def _config(owner: Owner, connection) -> Config:
    versions = str(owner.versions)
    if os.pathsep in versions:
        raise ValueError(f"migration path must not contain {os.pathsep!r}: {versions}")
    config = Config()
    # %% because Alembic interpolates option values
    config.set_main_option("script_location", str(Path(__file__).parent).replace("%", "%%"))
    # "os": split version_locations only on os.pathsep, never on spaces or commas
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", versions.replace("%", "%%"))
    config.attributes["owner"] = owner.name
    config.attributes["connection"] = connection
    return config


class _Runner:
    """Resolves the engine once, disposes it only when it built it."""

    def __init__(self, database_url: str | None, engine: Engine | None):
        self._own = engine is None
        self.engine = engine or create_engine(database_url or get_settings().database_url, poolclass=NullPool)

    def __enter__(self) -> Engine:
        return self.engine

    def __exit__(self, *exc):
        if self._own:
            self.engine.dispose()


def upgrade(database_url: str | None = None, owners_: list[Owner] | None = None,
            *, engine: Engine | None = None) -> None:
    with _Runner(database_url, engine) as eng:
        for owner in owners_ or owners():
            with eng.begin() as conn:
                command.upgrade(_config(owner, conn), "head")


def downgrade(database_url: str | None = None, owners_: list[Owner] | None = None,
              *, engine: Engine | None = None) -> None:
    with _Runner(database_url, engine) as eng:
        for owner in reversed(owners_ or owners()):
            with eng.begin() as conn:
                command.downgrade(_config(owner, conn), "base")


def current(database_url: str | None = None, owners_: list[Owner] | None = None,
            *, engine: Engine | None = None) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    with _Runner(database_url, engine) as eng, eng.connect() as conn:
        for owner in owners_ or owners():
            table = f'"{owner.name}".alembic_version'
            if conn.execute(text("SELECT to_regclass(:t)"), {"t": table}).scalar_one() is None:
                result[owner.name] = None
            else:
                result[owner.name] = conn.execute(text(f"SELECT version_num FROM {table}")).scalar_one_or_none()
    return result


def heads(owners_: list[Owner] | None = None) -> dict[str, str]:
    result: dict[str, str] = {}
    for owner in owners_ or owners():
        found = ScriptDirectory.from_config(_config(owner, None)).get_heads()
        if len(found) != 1:
            raise ValueError(f"{owner.name} has {len(found)} migration heads, expected 1")
        result[owner.name] = found[0]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kernel.migrations")
    parser.add_argument("action", choices=["upgrade", "downgrade", "current"])
    parser.add_argument("--database-url", default=None, help="default: DATABASE_URL")
    args = parser.parse_args(argv)
    actions: dict[str, Callable] = {"upgrade": upgrade, "downgrade": downgrade, "current": current}
    try:
        actions[args.action](args.database_url)
        revisions = current(args.database_url)
    except Exception as exc:  # never print the URL: it carries a password
        print(f"{args.action} failed: {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}",
              file=sys.stderr)
        return 1
    for name, revision in revisions.items():
        print(f"{name} {revision}")
    return 0
