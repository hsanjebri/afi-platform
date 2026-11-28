"""The data command: guard, source choice, idempotence and silence. Every test builds its own files."""
import json
import logging
import os
import shutil
import subprocess
import sys
import warnings
from datetime import date
from pathlib import Path

import openpyxl
import pytest
from openpyxl.workbook.defined_name import DefinedName
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app import load_data
from app.load_data import (
    AMBIGUOUS_DATA, CLEAN_FILES, CONNECTION_OPTIONS_REFUSED, FAILED, LOADED, NOT_STACK_DATABASE, RAW_FILES,
    AmbiguousData, ConnectionOptionsRefused, choose_source, database_marker, marker_in,
    refuse_connection_options,
)
from kernel.config import get_settings
from kernel.migrations import upgrade
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.proc_importers.contract import ImportReport, write_synthetic_dataset

AS_OF = date(2026, 11, 27)
PLATFORM_DIR = Path(__file__).resolve().parents[2]
URL = "postgresql+psycopg://afi:afi_local@localhost:5460/afi"


def _synthetic(folder: Path) -> Path:
    write_synthetic_dataset(folder, AS_OF)
    return folder


def _snapshot(folder: Path) -> list[tuple[str, int, int]]:
    return sorted((str(p.relative_to(folder)), p.stat().st_mtime_ns, p.stat().st_size)
                  for p in folder.rglob("*") if p.is_file())


def _folder(tmp_path: Path, *, origin: str, form: str) -> Path:
    """A mounted folder of the given origin and form, made from the synthetic set."""
    folder = _synthetic(tmp_path / f"{origin}-{form}")
    if form == "clean":
        shutil.rmtree(folder / "raw")
    else:
        shutil.rmtree(folder / "clean")
    if origin == "afi":
        (folder / "SYNTHETIC.md").unlink()
    return folder


# ---------------------------------------------------------------- unit

@pytest.mark.parametrize("query", ["options=-c%20afi.stack%3Dcompose", "OPTIONS=x", "service=s", "Service=s",
                                   "options="])
def test_url_with_options_is_refused(query):
    with pytest.raises(ConnectionOptionsRefused):
        refuse_connection_options(f"{URL}?{query}", {})


@pytest.mark.parametrize("name", ["PGOPTIONS", "PGSERVICE"])
def test_pgoptions_env_is_refused(name):
    with pytest.raises(ConnectionOptionsRefused):
        refuse_connection_options(URL, {name: "-c afi.stack=compose"})


def test_plain_url_is_accepted():
    refuse_connection_options(URL, {})
    refuse_connection_options(f"{URL}?sslmode=disable&connect_timeout=3", {"PGOPTIONS": "", "PATH": "/bin"})


def test_marker_parsing_boundaries():
    assert marker_in(["afi.stack=compose"])
    assert marker_in(["other.setting=1", "afi.stack=compose"])
    for bad in (["afi.stack=Compose"], ["afi.stack=compose "], ["afi.stack=compose2"], ["afi.stack="],
                ["xafi.stack=compose"], [], None):
        assert not marker_in(bad)


@pytest.mark.parametrize("name", [*CLEAN_FILES, *RAW_FILES])
def test_half_pair_is_ambiguous(tmp_path, name):
    folder = tmp_path / "d"
    (folder / Path(name).parent).mkdir(parents=True)
    (folder / name).write_text("x")
    with pytest.raises(AmbiguousData) as exc:
        choose_source(folder)
    assert Path(name).name not in str(exc.value)  # it names the missing file of the pair, not the present one


def test_clean_wins_over_raw(tmp_path):
    folder = _synthetic(tmp_path / "d")
    assert (folder / "raw").is_dir() and (folder / "clean").is_dir()
    source = choose_source(folder)
    assert (source.form, source.provenance) == ("clean", "mounted")


def test_generated_when_nothing_mounted(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    for folder in (tmp_path / "missing", empty):
        source = choose_source(folder)
        assert (source.origin, source.form, source.provenance) == ("synthetic", "generated", "generated")


def test_origin_follows_synthetic_label_only(tmp_path):
    for form in ("clean", "raw"):
        assert choose_source(_folder(tmp_path, origin="synthetic", form=form)).origin == "synthetic"
        assert choose_source(_folder(tmp_path, origin="afi", form=form)).origin == "afi"
    stray = tmp_path / "stray"
    stray.mkdir()
    (stray / "SYNTHETIC.md").write_text("x")
    assert choose_source(stray).provenance == "generated"


def test_library_writes_to_fd2_and_warnings_are_discarded(tmp_path, monkeypatch, capfd):
    def noisy(from_raw=False):
        os.write(2, b"ZZ-LEAK")
        os.write(1, b"ZZ-LEAK")
        warnings.warn("ZZ-LEAK")
        logging.getLogger("openpyxl").error("ZZ-LEAK")
        return ImportReport(as_of=AS_OF, regenerated_from_raw=from_raw, tender_lots=7, plan_items=3)

    monkeypatch.setattr(load_data, "import_afi", noisy)
    monkeypatch.setattr(load_data, "_is_stack_database", lambda url: True)
    folder = _folder(tmp_path, origin="afi", form="clean")
    assert load_data.main(["--data-dir", str(folder)]) == LOADED
    out, err = capfd.readouterr()
    assert "ZZ-LEAK" not in out + err
    assert "Lots d'appels d'offres : 7" in out and "Lignes du plan : 3" in out
    assert logging.root.manager.disable == logging.NOTSET  # logging is switched back on


def test_parser_appends_options(monkeypatch):
    monkeypatch.delenv("AFI_LOAD_DATA_DIR", raising=False)
    args = load_data.build_parser().parse_args(["--json", "--data-dir", "/x"])
    assert args.json and args.data_dir == "/x"
    assert load_data.build_parser().parse_args([]).data_dir == "/srv/afi-data"
    monkeypatch.setenv("AFI_LOAD_DATA_DIR", "/y")
    assert load_data.build_parser().parse_args([]).data_dir == "/y"


def test_main_refuses_connection_options(monkeypatch, capfd):
    monkeypatch.setenv("PGOPTIONS", "-c afi.stack=compose")
    assert load_data.main([]) == CONNECTION_OPTIONS_REFUSED
    assert "afi.stack" not in capfd.readouterr().out


# ---------------------------------------------------------------- integration

def _alter(url: str, action: str) -> None:
    """ALTER DATABASE on a temporary database (the guard checks the registry), outside any transaction."""
    engine = guarded_engine(url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            name = conn.execute(text("SELECT current_database()")).scalar_one()
            conn.execute(text(f'ALTER DATABASE "{name}" {action}'))
    finally:
        engine.dispose()


def _mark(url: str) -> None:
    _alter(url, "SET afi.stack = 'compose'")


@pytest.fixture
def migrated_url(monkeypatch):
    monkeypatch.delenv("PGOPTIONS", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    with temporary_database() as url:
        upgrade(url)
        yield url


@pytest.fixture
def marked_url(migrated_url):
    _mark(migrated_url)
    return migrated_url


def _counts(url: str) -> tuple[int, int]:
    """Rows in the database itself (the configured tender source in tests is the JSON set, so not the API)."""
    engine = guarded_engine(url)
    try:
        with engine.connect() as conn:
            return (conn.execute(text("SELECT count(*) FROM proc_contracts.tender_lots")).scalar_one(),
                    conn.execute(text("SELECT count(*) FROM proc_contracts.plan_items")).scalar_one())
    finally:
        engine.dispose()


@pytest.mark.integration
def test_forged_session_option_is_not_a_marker(migrated_url):
    engine = create_engine(migrated_url, poolclass=NullPool, connect_args={"options": "-c afi.stack=compose"})
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT current_setting('afi.stack', true)")).scalar_one() == "compose"
            assert database_marker(conn) is False
    finally:
        engine.dispose()


@pytest.mark.integration
def test_database_without_marker_is_refused_and_untouched(migrated_url, tmp_path, capfd):
    folder = _folder(tmp_path, origin="afi", form="clean")
    with configured_database(migrated_url):
        assert load_data.main(["--data-dir", str(folder)]) == NOT_STACK_DATABASE
        assert _counts(migrated_url) == (0, 0)
    out, err = capfd.readouterr()
    assert out == "" and migrated_url not in err


@pytest.mark.integration
def test_developer_database_with_module_tables_but_no_marker_is_refused(migrated_url, tmp_path):
    folder = _folder(tmp_path, origin="synthetic", form="clean")
    with configured_database(migrated_url):
        _mark(migrated_url)
        assert load_data.main(["--data-dir", str(folder)]) == LOADED
        _alter(migrated_url, "RESET afi.stack")  # the developer's database: tables and rows, marker absent
        before = _counts(migrated_url)
        assert before[0] == 21
        assert load_data.main(["--data-dir", str(folder)]) == NOT_STACK_DATABASE
        assert _counts(migrated_url) == before


@pytest.mark.integration
def test_marked_database_loads(marked_url, tmp_path, capfd):
    folder = _folder(tmp_path, origin="afi", form="clean")
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(folder), "--json"]) == LOADED
        assert _counts(marked_url)[0] == 21
    result = json.loads(capfd.readouterr().out)
    assert result["tender_lots"] == 21 and result["origin"] == "afi" and result["provenance"] == "mounted"


@pytest.mark.integration
@pytest.mark.parametrize("origin", ["afi", "synthetic"])
@pytest.mark.parametrize("form", ["clean", "raw"])
def test_four_combinations_origin_and_form(marked_url, tmp_path, capfd, origin, form):
    folder = _folder(tmp_path, origin=origin, form=form)
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(folder)]) == LOADED
        assert _counts(marked_url)[0] == 21
    out = capfd.readouterr().out
    assert ("données AFI" in out) == (origin == "afi")
    assert ("jeu synthétique (simulé), aucune donnée AFI" in out) == (origin == "synthetic")
    assert ("classeurs bruts" in out) == (form == "raw")
    assert ("fichiers clean" in out) == (form == "clean")


@pytest.mark.integration
def test_generated_set_is_loaded_and_labelled_simule(marked_url, tmp_path, capfd):
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(tmp_path / "nothing"), "--json"]) == LOADED
        assert _counts(marked_url)[0] == 21
    result = json.loads(capfd.readouterr().out)
    assert (result["origin"], result["provenance"]) == ("synthetic", "generated")


@pytest.mark.integration
def test_half_pair_makes_main_refuse(marked_url, tmp_path):
    folder = _folder(tmp_path, origin="afi", form="clean")
    (folder / CLEAN_FILES[1]).unlink()
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(folder)]) == AMBIGUOUS_DATA
        assert _counts(marked_url) == (0, 0)


@pytest.mark.integration
def test_unmigrated_database_exits_one(tmp_path, monkeypatch, capfd):
    monkeypatch.delenv("PGOPTIONS", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    with temporary_database() as url:
        _mark(url)
        with configured_database(url):
            assert load_data.main(["--data-dir", str(_folder(tmp_path, origin="afi", form="clean"))]) == FAILED
    assert "migrations" in capfd.readouterr().err


@pytest.mark.integration
def test_second_run_is_idempotent(marked_url, tmp_path):
    folder = _folder(tmp_path, origin="afi", form="clean")
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(folder)]) == LOADED
        first = _counts(marked_url)
        assert load_data.main(["--data-dir", str(folder)]) == LOADED
        assert _counts(marked_url) == first == (21, first[1])


@pytest.mark.integration
@pytest.mark.parametrize("form", ["clean", "raw"])
def test_mounted_folder_never_written(marked_url, tmp_path, form):
    folder = _folder(tmp_path, origin="afi", form=form)
    before = _snapshot(folder)
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(folder)]) == LOADED
    assert _snapshot(folder) == before


@pytest.mark.integration
def test_output_holds_counts_and_labels_only(marked_url, tmp_path, capfd):
    folder = _folder(tmp_path, origin="afi", form="raw")
    with configured_database(marked_url):
        for extra in ([], ["--json"]):
            assert load_data.main(["--data-dir", str(folder), *extra]) == LOADED
    out, err = capfd.readouterr()
    everything = out + err
    assert "Objet fictif" not in everything
    assert str(folder) not in everything and str(tmp_path) not in everything
    assert "afi_local" not in everything and "postgresql" not in everything and "localhost" not in everything
    assert "suivi_ao" not in everything


@pytest.mark.integration
def test_settings_restored_after_run(marked_url, tmp_path, monkeypatch):
    monkeypatch.setenv("RASSED_DATA_DIR", "/previous/folder")
    folder = _folder(tmp_path, origin="afi", form="clean")
    with configured_database(marked_url):
        get_settings.cache_clear()
        assert load_data.main(["--data-dir", str(folder)]) == LOADED
        assert os.environ["RASSED_DATA_DIR"] == "/previous/folder"
        assert get_settings().rassed.data_dir == Path("/previous/folder")
    monkeypatch.delenv("RASSED_DATA_DIR")
    get_settings.cache_clear()


@pytest.mark.integration
def test_workbook_warning_marker_never_reaches_output(marked_url, tmp_path):
    folder = _folder(tmp_path, origin="afi", form="raw")
    workbook_path = folder / RAW_FILES[0]
    wb = openpyxl.load_workbook(workbook_path)
    wb.worksheets[0].defined_names["_xlnm.Print_Area"] = DefinedName(
        "_xlnm.Print_Area", localSheetId=0, attr_text="ZZ-LEAK-MARKER")
    wb.save(workbook_path)
    env = {**os.environ, "DATABASE_URL": marked_url}
    for name in ("PGOPTIONS", "PGSERVICE"):
        env.pop(name, None)
    done = subprocess.run([sys.executable, "-m", "app.load_data", "--data-dir", str(folder)],
                          cwd=PLATFORM_DIR, env=env, capture_output=True, text=True, timeout=120)
    assert "ZZ-LEAK-MARKER" not in done.stdout + done.stderr
    assert done.returncode == LOADED, done.stderr


# ---------------------------------------------------------------- marker scope

@pytest.mark.integration
def test_marker_on_another_database_does_not_count(migrated_url, tmp_path, capfd):
    folder = _folder(tmp_path, origin="afi", form="clean")
    with temporary_database() as second_url:
        upgrade(second_url)
        _mark(migrated_url)  # the first database is the stack's; the second one is not
        with configured_database(second_url):
            assert load_data.main(["--data-dir", str(folder)]) == NOT_STACK_DATABASE
            assert _counts(second_url) == (0, 0)
        with configured_database(migrated_url):
            assert load_data.main(["--data-dir", str(folder)]) == LOADED  # the marked one still loads
    out, err = capfd.readouterr()
    assert "marqueur absent" in err


@pytest.mark.integration
def test_role_level_setting_in_the_database_is_not_a_marker(migrated_url, tmp_path):
    folder = _folder(tmp_path, origin="afi", form="clean")
    engine = guarded_engine(migrated_url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            name = conn.execute(text("SELECT current_database()")).scalar_one()
            role = conn.execute(text("SELECT current_user")).scalar_one()
            target = f'"{role}" IN DATABASE "{name}"'
            conn.execute(text(f"ALTER ROLE {target} SET afi.stack = 'compose'"))
            try:
                # the entry exists in the catalogue, for this database, but it belongs to a role
                assert conn.execute(text(
                    "SELECT count(*) FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase "
                    "WHERE d.datname = current_database() AND s.setrole <> 0")).scalar_one() == 1
                with configured_database(migrated_url):
                    assert load_data.main(["--data-dir", str(folder)]) == NOT_STACK_DATABASE
                    assert _counts(migrated_url) == (0, 0)
            finally:
                conn.execute(text(f"ALTER ROLE {target} RESET afi.stack"))
    finally:
        engine.dispose()


# ---------------------------------------------------------------- error output

def test_connection_error_prints_the_class_name_only(monkeypatch, capfd):
    monkeypatch.delenv("PGOPTIONS", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://afi:zz-leak-pw@zz-leak-host.invalid:5432/zz-leak-db")
    get_settings.cache_clear()
    try:
        assert load_data.main([]) == FAILED
    finally:
        get_settings.cache_clear()
    os.write(2, b"later-error\n")
    print("later-output")
    out, err = capfd.readouterr()
    everything = (out + err).lower()
    assert "zz-leak" not in everything
    assert "Échec : OperationalError" in err
    assert "later-error" in err and "later-output" in out  # the streams are not left silenced


@pytest.mark.integration
def test_validation_error_prints_the_class_name_only(marked_url, tmp_path, capfd):
    folder = _folder(tmp_path, origin="afi", form="clean")
    tenders = folder / CLEAN_FILES[0]
    rows = json.loads(tenders.read_text(encoding="utf-8"))
    rows[0]["opening"] = "ZZ-LEAK-VALUE"  # a record that is well formed except for one value
    tenders.write_text(json.dumps(rows), encoding="utf-8")
    with configured_database(marked_url):
        assert load_data.main(["--data-dir", str(folder)]) == FAILED
        assert _counts(marked_url) == (0, 0)
    os.write(2, b"later-error\n")
    print("later-output")
    out, err = capfd.readouterr()
    assert "zz-leak" not in (out + err).lower()
    assert "Échec : " in err and "ValidationError" in err
    assert "later-error" in err and "later-output" in out


@pytest.mark.integration
def test_generated_set_reports_clean_form_and_follows_the_configured_date(marked_url, tmp_path, monkeypatch, capfd):
    monkeypatch.setenv("AS_OF", "2031-03-04")  # the generator's own default date is different
    get_settings.cache_clear()
    given: list[date | None] = []

    def spy(folder, as_of=None):
        given.append(as_of)
        return write_synthetic_dataset(folder, as_of)

    monkeypatch.setattr(load_data, "write_synthetic_dataset", spy)
    try:
        with configured_database(marked_url):
            assert load_data.main(["--data-dir", str(tmp_path / "nothing"), "--json"]) == LOADED
    finally:
        monkeypatch.delenv("AS_OF")
        get_settings.cache_clear()
    result = json.loads(capfd.readouterr().out)
    assert (result["origin"], result["form"], result["provenance"]) == ("synthetic", "clean", "generated")
    assert given == [date(2031, 3, 4)]  # the generator is given the configured date, not its default
    assert result["as_of"] == "2031-03-04"
