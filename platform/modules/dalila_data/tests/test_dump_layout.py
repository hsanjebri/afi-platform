"""The dump's table definitions still match STAGING_LAYOUT.

Only the lines between `CREATE TABLE` and the closing `)` of each block are read: table names, column names and
declared types. No other line of the dump is looked at, and no message below ever carries a row value.
"""
import hashlib
import re

import pytest

from modules.dalila_data.settings import get_dalila_settings
from modules.dalila_data.staging import MYSQL_TO_STAGING_TYPE, STAGING_LAYOUT

DUMP = get_dalila_settings().dump_path()

pytestmark = [
    pytest.mark.dalila_dump,
    pytest.mark.skipif(not DUMP.is_file(), reason="dalila_dump: the dump file is absent from this checkout"),
]

_CREATE = re.compile(r"^CREATE TABLE `(?P<table>[^`]+)`")
_COLUMN = re.compile(r"^\s+`(?P<name>[^`]+)`\s+(?P<type>[A-Za-z]+)(?:\((?P<args>[0-9, ]+)\))?(?P<unsigned>\s+unsigned)?", re.I)


def _sha256() -> str:
    digest = hashlib.sha256()
    with DUMP.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


_SHA_AT_START = _sha256() if DUMP.is_file() else ""


def read_definitions(path) -> dict[str, list[tuple[str, str]]]:
    """table -> [(lowercased column name, mapping key of MYSQL_TO_STAGING_TYPE)], in source order."""
    tables: dict[str, list[tuple[str, str]]] = {}
    current: list[tuple[str, str]] | None = None
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if current is None:
                opened = _CREATE.match(line)
                if opened:
                    current = tables.setdefault(opened["table"].lower(), [])
                continue
            if line.startswith(")"):
                current = None
                continue
            column = _COLUMN.match(line)
            if column:
                current.append((column["name"].lower(), mapping_key(column)))
    return tables


def mapping_key(column: re.Match) -> str:
    """The MYSQL_TO_STAGING_TYPE key of a declared column type (width and unsigned taken into account)."""
    base = column["type"].lower()
    unsigned = bool(column["unsigned"])
    if base == "int":
        if unsigned:
            return "int unsigned"
        width = int(column["args"]) if column["args"] else 11
        return "int(n>=10)" if width >= 10 else "int(n<10)"
    if base == "bigint" and unsigned:
        return "bigint unsigned"
    return base


def layout_problems(definitions, layout) -> list[str]:
    """Differences between the dump's definitions and the layout, as messages made of names and types only."""
    problems = []
    for table in sorted(set(layout) - set(definitions)):
        problems.append(f"table {table}: missing from the dump")
    for table in sorted(set(definitions) - set(layout)):
        problems.append(f"table {table}: not in the layout")
    for table in sorted(set(layout) & set(definitions)):
        dumped = [name for name, _ in definitions[table]]
        expected = [column.name for column in layout[table]]
        if dumped != expected:
            for name in sorted(set(expected) - set(dumped)):
                problems.append(f"table {table}: column {name} missing from the dump")
            for name in sorted(set(dumped) - set(expected)):
                problems.append(f"table {table}: column {name} not in the layout")
            if set(dumped) == set(expected):
                problems.append(f"table {table}: columns are in a different order")
            continue
        for (name, key), column in zip(definitions[table], layout[table]):
            mapped = MYSQL_TO_STAGING_TYPE.get(key)
            if mapped != column.pg_type:
                problems.append(f"table {table}: column {name} declared {key} maps to {mapped}, layout has {column.pg_type}")
    return problems


def test_dump_layout_matches_staging_layout():
    problems = layout_problems(read_definitions(DUMP), STAGING_LAYOUT)
    assert not problems, "\n".join(problems)


def test_layout_disagreement_is_reported_by_names_only(monkeypatch):
    """Break a copy of the layout in three ways: the check fails, and its message holds names and types only."""
    broken = dict(STAGING_LAYOUT)
    broken["zones"] = tuple(
        column._replace(pg_type="text") if index == 0 else column for index, column in enumerate(STAGING_LAYOUT["zones"])
    )
    broken["lots"] = STAGING_LAYOUT["lots"][1:]
    del broken["zone_kml"]
    monkeypatch.setattr("modules.dalila_data.tests.test_dump_layout.STAGING_LAYOUT", broken)

    definitions = read_definitions(DUMP)
    problems = layout_problems(definitions, STAGING_LAYOUT)
    assert len(problems) == 3
    with pytest.raises(AssertionError):
        test_dump_layout_matches_staging_layout()

    allowed = {"table", "column", "declared", "maps", "to", "layout", "has", "missing", "from", "the", "dump", "not", "in"}
    for table, columns in definitions.items():
        allowed.add(table)
        allowed.update(name for name, _ in columns)
        allowed.update(key for _, key in columns)
    for table in broken:
        allowed.add(table)
    for pg_type in set(MYSQL_TO_STAGING_TYPE.values()) | {"None"}:
        allowed.update(pg_type.split())
    for key in MYSQL_TO_STAGING_TYPE:
        allowed.update(re.findall(r"\w+", key))
    for message in problems:
        words = set(re.findall(r"\w+", message))
        assert words <= allowed, "a message holds a word that is neither a name nor a type"


def test_dump_is_not_modified_by_tests():
    assert _sha256() == _SHA_AT_START
