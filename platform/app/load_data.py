"""One command that loads the data: `python -m app.load_data [--data-dir DIR] [--json]`.

It refuses any database that is not the stack's own. The proof is a database-level setting that the stack's
init script stores in the PostgreSQL catalogue; it is read from the catalogue, never from a session value, and
a connection string or environment that could inject session settings is refused first.

It prints its own fixed messages and counts only: whatever a library says while files are read is discarded.
"""
import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
import warnings
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from kernel.config import get_settings
from modules.proc_importers.contract import import_afi, write_synthetic_dataset

STACK_SETTING = "afi.stack"
STACK_MARKER = "compose"
CLEAN_FILES = ("clean/tenders_2026.json", "clean/plan_2026.json")
RAW_FILES = ("raw/suivi_ao_2026.xlsx", "raw/plan_previsionnel_2026.xlsx")
SYNTHETIC_LABEL = "SYNTHETIC.md"
DEFAULT_DATA_DIR = "/srv/afi-data"

LOADED = 0
FAILED = 1
NOT_STACK_DATABASE = 2
AMBIGUOUS_DATA = 3
CONNECTION_OPTIONS_REFUSED = 4

_REFUSED_URL_KEYS = {"options", "service"}
_REFUSED_ENV = ("PGOPTIONS", "PGSERVICE")

_MARKER_QUERY = text(
    "SELECT s.setconfig FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase "
    "WHERE d.datname = current_database() AND s.setrole = 0"
)


class ConnectionOptionsRefused(Exception):
    """The URL or the environment could inject session settings into the checked connection."""


class AmbiguousData(Exception):
    """The mounted folder holds some, but not all, files of a pair."""


@dataclass(frozen=True)
class Source:
    origin: str      # "afi" or "synthetic": the label only
    form: str        # "clean", "raw" or "generated": the files only
    provenance: str  # "mounted" or "generated"


def refuse_connection_options(url: str, env: Mapping[str, str]) -> None:
    # make_url drops a key with an empty value, so the raw query string is read as well
    keys = [*make_url(url).query, *(k for k, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True))]
    for key in keys:
        if key.lower() in _REFUSED_URL_KEYS:
            raise ConnectionOptionsRefused("url")
    for name in _REFUSED_ENV:
        if env.get(name, ""):
            raise ConnectionOptionsRefused("environment")


def marker_in(setconfig: list[str] | None) -> bool:
    return bool(setconfig) and f"{STACK_SETTING}={STACK_MARKER}" in setconfig


def database_marker(conn) -> bool:
    """True when the current database's own catalogue entry carries the stack marker (never a session value)."""
    return any(marker_in(row[0]) for row in conn.execute(_MARKER_QUERY))


def choose_source(data_dir: Path) -> Source:
    data_dir = Path(data_dir)
    origin = "synthetic" if (data_dir / SYNTHETIC_LABEL).is_file() else "afi"
    if all((data_dir / f).is_file() for f in CLEAN_FILES):
        return Source(origin, "clean", "mounted")
    if all((data_dir / f).is_file() for f in RAW_FILES):
        return Source(origin, "raw", "mounted")
    for f in (*CLEAN_FILES, *RAW_FILES):
        if (data_dir / f).is_file():
            missing = [m for m in (CLEAN_FILES if f in CLEAN_FILES else RAW_FILES)
                       if not (data_dir / m).is_file()]
            raise AmbiguousData(missing[0])
    return Source("synthetic", "generated", "generated")


@contextmanager
def silenced() -> Iterator[None]:
    """Discard warnings, logging and everything written to file descriptors 1 and 2; restore in `finally`."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    saved = [os.dup(1), os.dup(2)]
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            logging.disable(logging.CRITICAL)
            try:
                os.dup2(null, 1)
                os.dup2(null, 2)
                yield
            finally:
                for stream in (sys.stdout, sys.stderr):
                    try:
                        stream.flush()
                    except Exception:
                        pass
                os.dup2(saved[0], 1)
                os.dup2(saved[1], 2)
                logging.disable(logging.NOTSET)
    finally:
        os.close(null)
        for fd in saved:
            os.close(fd)


@contextmanager
def _data_dir_setting(folder: Path) -> Iterator[None]:
    previous = os.environ.get("RASSED_DATA_DIR")
    os.environ["RASSED_DATA_DIR"] = str(folder)
    get_settings.cache_clear()
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("RASSED_DATA_DIR", None)
        else:
            os.environ["RASSED_DATA_DIR"] = previous
        get_settings.cache_clear()


def load(data_dir: Path) -> dict:
    """Load the folder (or a generated set) into the configured database; return the report as a dict."""
    source = choose_source(data_dir)
    with tempfile.TemporaryDirectory(prefix="afi-load-") as tmp:
        work = Path(tmp)
        with silenced():
            if source.form == "generated":
                write_synthetic_dataset(work, as_of=get_settings().today())
                folder = work
            elif source.form == "raw":
                (work / "raw").mkdir()
                for name in RAW_FILES:
                    shutil.copyfile(Path(data_dir) / name, work / name)
                folder = work
            else:
                folder = Path(data_dir)
            with _data_dir_setting(folder):
                report = import_afi(from_raw=(source.form == "raw"))
    return {
        "origin": source.origin,
        "form": "raw" if source.form == "raw" else "clean",
        "provenance": source.provenance,
        "as_of": report.as_of.isoformat(),
        "tender_lots": report.tender_lots,
        "plan_items": report.plan_items,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.load_data",
        description="Charge les données (suivi des appels d'offres et plan annuel) dans la base de la pile.")
    parser.add_argument("--data-dir", default=os.environ.get("AFI_LOAD_DATA_DIR") or DEFAULT_DATA_DIR,
                        help="dossier de données monté (défaut : $AFI_LOAD_DATA_DIR ou /srv/afi-data)")
    parser.add_argument("--json", action="store_true", help="résultat en JSON")
    return parser


def _is_stack_database(url: str) -> bool:
    engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as conn:
            return database_marker(conn)
    finally:
        engine.dispose()


def _print_report(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return
    origin = ("données AFI" if result["origin"] == "afi"
              else "jeu synthétique (simulé), aucune donnée AFI")
    form = "classeurs bruts" if result["form"] == "raw" else "fichiers clean"
    print(f"Origine : {origin}")
    print(f"Forme : {form}")
    print(f"Date de référence : {result['as_of']}")
    print(f"Lots d'appels d'offres : {result['tender_lots']}")
    print(f"Lignes du plan : {result['plan_items']}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        url = get_settings().database_url
        try:
            refuse_connection_options(url, os.environ)
        except ConnectionOptionsRefused:
            print("Refusé : options de connexion (options, service, PGOPTIONS, PGSERVICE) non admises.",
                  file=sys.stderr)
            return CONNECTION_OPTIONS_REFUSED
        if not _is_stack_database(url):
            print("Refusé : cette base n'est pas celle de la pile (marqueur absent).", file=sys.stderr)
            return NOT_STACK_DATABASE
        try:
            result = load(Path(args.data_dir))
        except AmbiguousData as exc:
            print(f"Refusé : dossier de données ambigu, fichier manquant : {exc}", file=sys.stderr)
            return AMBIGUOUS_DATA
    except Exception as exc:
        if type(exc).__name__ == "SchemaNotMigrated":
            print("Échec : lancez d'abord les migrations.", file=sys.stderr)
        else:
            print(f"Échec : {type(exc).__name__}", file=sys.stderr)
        return FAILED
    _print_report(result, args.json)
    return LOADED


if __name__ == "__main__":
    sys.exit(main())
