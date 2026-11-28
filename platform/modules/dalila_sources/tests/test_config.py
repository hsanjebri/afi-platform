import os
import signal
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from kernel.config import REPO_ROOT
from modules.dalila_sources.config import MAX_FILE_BYTES, load_sources
from modules.dalila_sources.contract import SourceConfigInvalid, SourceSpec
from modules.dalila_sources.settings import DalilaSourcesSettings, get_dalila_sources_settings

EXAMPLE = Path(__file__).resolve().parents[1] / "sources.example.yaml"

TWO = """\
version: 1
sources:
  - {id: b-source, url: "https://www.example.org/b", kind: html, title: B}
  - {id: a-source, url: "https://www.example.org/a.pdf", kind: pdf, title: A, level: internal}
"""


def write(tmp_path, text, name="sources.yaml"):
    path = tmp_path / name
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def refused(path):
    with pytest.raises(SourceConfigInvalid) as caught:
        load_sources(path)
    return caught.value


def test_none_means_no_sources():
    assert load_sources(None) == []


def test_valid_file_loads_in_order(tmp_path):
    sources = load_sources(write(tmp_path, TWO))
    assert [s.id for s in sources] == ["b-source", "a-source"]
    assert all(isinstance(s, SourceSpec) for s in sources)
    assert [s.level for s in sources] == ["public", "internal"]
    assert sources[1].kind == "pdf"


def test_empty_list_is_valid(tmp_path):
    assert load_sources(write(tmp_path, "version: 1\nsources: []\n")) == []


def test_example_file_is_valid():
    sources = load_sources(EXAMPLE)
    assert len(sources) == 2
    for source in sources:
        assert source.url.split("/")[2].endswith("example.org")


def _entry(**changes):
    entry = {"id": "x", "url": "https://www.example.org/x", "kind": "html", "title": "X"}
    entry.update(changes)
    return "- " + repr(entry).replace("'", '"') + "\n"


def _doc(*entries, version="1"):
    return f"version: {version}\nsources:\n" + "".join("  " + e for e in entries)


CASES = {
    "too_large": ("too_large", lambda tmp: write(tmp, b"# " + b"x" * MAX_FILE_BYTES), None),
    "bad_yaml": ("bad_yaml", lambda tmp: write(tmp, "version: 1\nsources: [unclosed\n"), None),
    "bad_shape_list": ("bad_shape", lambda tmp: write(tmp, "- a\n- b\n"), None),
    "bad_shape_extra_key": ("bad_shape", lambda tmp: write(tmp, "version: 1\nsources: []\nother: 1\n"), None),
    "bad_shape_missing_key": ("bad_shape", lambda tmp: write(tmp, "version: 1\n"), None),
    "bad_shape_sources_not_list": ("bad_shape", lambda tmp: write(tmp, "version: 1\nsources: {a: 1}\n"), None),
    "bad_version": ("bad_version", lambda tmp: write(tmp, "version: 2\nsources: []\n"), None),
    "bad_version_bool": ("bad_version", lambda tmp: write(tmp, "version: true\nsources: []\n"), None),
    "bad_entry_not_mapping": ("bad_entry", lambda tmp: write(tmp, _doc(_entry(), "- just text\n")), 1),
    "bad_entry_unknown_field": ("bad_entry", lambda tmp: write(tmp, _doc(_entry(extra="1"))), 0),
    "bad_entry_bad_kind": ("bad_entry", lambda tmp: write(tmp, _doc(_entry(), _entry(id="y", kind="doc"))), 1),
    "bad_entry_bad_id": ("bad_entry", lambda tmp: write(tmp, _doc(_entry(id="UPPER"))), 0),
    "bad_entry_scheme": ("bad_entry", lambda tmp: write(tmp, _doc(_entry(url="ftp://www.example.org/x"))), 0),
    "bad_entry_policy_private": ("bad_entry", lambda tmp: write(tmp, _doc(_entry(url="http://127.0.0.1/x"))), 0),
    "bad_entry_policy_port": (
        "bad_entry", lambda tmp: write(tmp, _doc(_entry(url="https://www.example.org:8443/x"))), 0),
    "duplicate_id": (
        "duplicate_id", lambda tmp: write(tmp, _doc(_entry(), _entry(url="https://www.example.org/y"))), 1),
    "duplicate_url": ("duplicate_url", lambda tmp: write(tmp, _doc(_entry(), _entry(id="y"))), 1),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_problem_code(tmp_path, case):
    code, build, position = CASES[case]
    problem = refused(build(tmp_path))
    assert problem.problem == code
    assert problem.position == position


def test_unreadable_file(tmp_path):
    assert refused(tmp_path / "missing.yaml").problem == "unreadable"
    assert refused(tmp_path).problem == "unreadable"  # a directory


def test_fifo_is_refused_without_blocking(tmp_path):
    fifo = tmp_path / "sources.yaml"
    os.mkfifo(fifo)

    def too_slow(signum, frame):
        raise AssertionError("load_sources blocked on a FIFO")

    previous = signal.signal(signal.SIGALRM, too_slow)
    signal.alarm(5)
    try:
        problem = refused(fifo)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    assert problem.problem == "unreadable" and problem.position is None


def test_symlink_to_a_regular_file_is_allowed(tmp_path):
    target = write(tmp_path, TWO, name="real.yaml")
    link = tmp_path / "link.yaml"
    link.symlink_to(target)
    assert [s.id for s in load_sources(link)] == ["b-source", "a-source"]


def test_file_of_exactly_the_cap_is_read(tmp_path):
    body = b"version: 1\nsources: []\n"
    path = write(tmp_path, body + b"#" * (MAX_FILE_BYTES - len(body)))
    assert load_sources(path) == []
    path = write(tmp_path, body + b"#" * (MAX_FILE_BYTES - len(body) + 1), name="over.yaml")
    assert refused(path).problem == "too_large"


def test_invalid_utf8_is_bad_yaml(tmp_path):
    assert refused(write(tmp_path, b"version: 1\nsources: []\n# \xff\xfe\n")).problem == "bad_yaml"


def test_custom_tag_is_refused(tmp_path):
    text = "version: 1\nsources: !!python/object/apply:os.system ['echo hi']\n"
    assert refused(write(tmp_path, text)).problem == "bad_yaml"
    assert refused(write(tmp_path, "version: 1\nsources: !custom [1]\n", name="b.yaml")).problem == "bad_yaml"


def test_alias_expansion_is_cheap_and_refused(tmp_path):
    text = "version: 1\nsources:\n  - &l0 [x, x, x, x, x, x, x, x, x, x]\n"
    for i in range(1, 12):
        text += f"  - &l{i} [" + ", ".join([f"*l{i - 1}"] * 10) + "]\n"
    started = time.monotonic()
    problem = refused(write(tmp_path, text))
    assert time.monotonic() - started < 2
    assert (problem.problem, problem.position) == ("bad_entry", 0)


def test_problem_text_carries_no_content(tmp_path):
    secret = "https://user:secret-token@www.example.org/private?key=abc"
    for text in (
        _doc(_entry(url=secret)),
        _doc(_entry(title="")),
        _doc(_entry(), _entry(url="https://www.example.org/secret-path-xyz")),
        "version: 1\nsources: [secret-token\n",
        "secret-token: 1\nversion: 1\nsources: []\n",
    ):
        problem = refused(write(tmp_path, text))
        assert "secret" not in str(problem) and "example.org" not in str(problem)
        assert str(problem) == (problem.problem if problem.position is None else f"{problem.problem} (entry {problem.position})")
        assert problem.__cause__ is None and (problem.__context__ is None or problem.__suppress_context__)


def test_settings_defaults_and_prefix(monkeypatch):
    for name in ("DALILA_SOURCES_DEADLINE_S", "DALILA_SOURCE", "DALILA_SOURCES_FILE", "DALILA_SOURCES_STORE"):
        monkeypatch.delenv(name, raising=False)
    defaults = DalilaSourcesSettings(_env_file=None)
    assert defaults.store == "db" and defaults.file is None and defaults.file_path is None
    assert (defaults.connect_timeout_s, defaults.read_timeout_s, defaults.deadline_s) == (10, 20, 60)
    assert (defaults.max_redirects, defaults.max_head_bytes) == (3, 65536)
    assert (defaults.max_html_bytes, defaults.max_pdf_bytes) == (5 * 2**20, 25 * 2**20)
    assert (defaults.max_text_chars, defaults.max_pdf_pages) == (1_000_000, 500)
    assert (defaults.extract_timeout_s, defaults.pdf_memory_mb) == (60, 1024)
    assert defaults.user_agent == "AFI-Dalila-SourcesReader/1.0"
    monkeypatch.setenv("DALILA_SOURCES_DEADLINE_S", "5")
    monkeypatch.setenv("DALILA_SOURCE", "x")
    monkeypatch.setenv("DALILA_SOURCES_STORE", "memory")
    configured = DalilaSourcesSettings(_env_file=None)
    assert configured.deadline_s == 5 and configured.store == "memory"
    assert not hasattr(configured, "source")


def test_unprefixed_variable_is_ignored(monkeypatch):
    monkeypatch.setenv("DEADLINE_S", "5")
    monkeypatch.setenv("MAX_REDIRECTS", "9")
    settings = DalilaSourcesSettings(_env_file=None)
    assert (settings.deadline_s, settings.max_redirects) == (60, 3)


NUMERIC = {
    "CONNECT_TIMEOUT_S": 10, "READ_TIMEOUT_S": 20, "DEADLINE_S": 60, "MAX_REDIRECTS": 3, "MAX_HEAD_BYTES": 65536,
    "MAX_HTML_BYTES": 5 * 2**20, "MAX_PDF_BYTES": 25 * 2**20, "MAX_TEXT_CHARS": 1_000_000, "MAX_PDF_PAGES": 500,
    "EXTRACT_TIMEOUT_S": 60, "PDF_MEMORY_MB": 1024,
}


@pytest.mark.parametrize("name", sorted(NUMERIC))
def test_numeric_bounds(monkeypatch, name):
    variable = f"DALILA_SOURCES_{name}"
    field = name.lower()
    monkeypatch.setenv(variable, "1")  # at the limit: the smallest accepted value
    assert getattr(DalilaSourcesSettings(_env_file=None), field) == 1
    for bad in ("0", "-1"):  # just past the limit
        monkeypatch.setenv(variable, bad)
        with pytest.raises(ValidationError):
            DalilaSourcesSettings(_env_file=None)
    if not name.endswith("_S"):
        return
    monkeypatch.setenv(variable, "0.001")
    assert getattr(DalilaSourcesSettings(_env_file=None), field) == 0.001
    monkeypatch.setenv(variable, "0.0")
    with pytest.raises(ValidationError):
        DalilaSourcesSettings(_env_file=None)


@pytest.mark.parametrize("name", sorted(NUMERIC))
def test_blank_value_means_default(monkeypatch, name):
    monkeypatch.setenv(f"DALILA_SOURCES_{name}", "")
    assert getattr(DalilaSourcesSettings(_env_file=None), name.lower()) == NUMERIC[name]
    monkeypatch.setenv(f"DALILA_SOURCES_{name}", "   ")
    try:
        value = getattr(DalilaSourcesSettings(_env_file=None), name.lower())
    except ValidationError:
        return  # whitespace is not blank for pydantic-settings; refusing is acceptable
    assert value == NUMERIC[name]


def test_blank_store_file_and_agent_mean_default(monkeypatch):
    monkeypatch.setenv("DALILA_SOURCES_STORE", "")
    monkeypatch.setenv("DALILA_SOURCES_FILE", "")
    monkeypatch.setenv("DALILA_SOURCES_USER_AGENT", "")
    settings = DalilaSourcesSettings(_env_file=None)
    assert settings.store == "db" and settings.file is None
    assert settings.user_agent == "AFI-Dalila-SourcesReader/1.0"


def test_blank_value_in_env_file_means_default(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DALILA_SOURCES_DEADLINE_S=\nDALILA_SOURCES_MAX_REDIRECTS=7\n", encoding="utf-8")
    settings = DalilaSourcesSettings(_env_file=env)
    assert settings.deadline_s == 60 and settings.max_redirects == 7


def test_bad_store_is_refused(monkeypatch):
    monkeypatch.setenv("DALILA_SOURCES_STORE", "file")
    with pytest.raises(ValidationError):
        DalilaSourcesSettings(_env_file=None)


def test_relative_file_resolves_against_repo_root(monkeypatch, tmp_path):
    monkeypatch.setenv("DALILA_SOURCES_FILE", "config/sources.yaml")
    assert DalilaSourcesSettings(_env_file=None).file_path == REPO_ROOT / "config" / "sources.yaml"
    monkeypatch.setenv("DALILA_SOURCES_FILE", str(tmp_path / "s.yaml"))
    assert DalilaSourcesSettings(_env_file=None).file_path == tmp_path / "s.yaml"


def test_settings_getter_is_cached():
    assert get_dalila_sources_settings() is get_dalila_sources_settings()
