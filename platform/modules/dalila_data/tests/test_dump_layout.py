"""The dump's table definitions still match STAGING_LAYOUT.

Only the lines between `CREATE TABLE` and the closing `)` of each block, and the `MODIFY` lines of the `ALTER TABLE`
blocks (where auto-increment is declared), are read: table names, column names, declared types and the AUTO_INCREMENT
modifier. No other line of the dump is looked at, and no message below ever carries a row value.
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
_ALTER = re.compile(r"^ALTER TABLE `(?P<table>[^`]+)`")
_MODIFY = re.compile(r"^\s+MODIFY `(?P<name>[^`]+)`[^;]*?\bAUTO_INCREMENT\b", re.I)
_COLUMN = re.compile(r"^\s+`(?P<name>[^`]+)`\s+(?P<type>[A-Za-z]+)(?:\((?P<args>[0-9, ]+)\))?(?P<unsigned>\s+unsigned)?", re.I)


def _sha256() -> str:
    digest = hashlib.sha256()
    with DUMP.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


_SHA_AT_START = _sha256() if DUMP.is_file() else ""


def read_auto_increment(path) -> set[tuple[str, str]]:
    """(table, column) pairs, lowercased, that an ALTER TABLE ... MODIFY declares AUTO_INCREMENT."""
    found: set[tuple[str, str]] = set()
    table = None
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            altered = _ALTER.match(line)
            if altered:
                table = altered["table"].lower()
                continue
            if table is None:
                continue
            modified = _MODIFY.match(line)
            if modified:
                found.add((table, modified["name"].lower()))
            if line.rstrip().endswith(";"):
                table = None
    return found


def read_definitions(path) -> dict[str, list[tuple[str, str]]]:
    """table -> [(lowercased column name, mapping key of MYSQL_TO_STAGING_TYPE)], in source order."""
    auto = read_auto_increment(path)
    tables: dict[str, list[tuple[str, str]]] = {}
    current: list[tuple[str, str]] | None = None
    table = ""
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if current is None:
                opened = _CREATE.match(line)
                if opened:
                    table = opened["table"].lower()
                    current = tables.setdefault(table, [])
                continue
            if line.startswith(")"):
                current = None
                continue
            column = _COLUMN.match(line)
            if column:
                name = column["name"].lower()
                key = mapping_key(column, (table, name) in auto)
                current.append((name, key))
    return tables


def mapping_key(column: re.Match, auto_increment: bool = False) -> str:
    """The MYSQL_TO_STAGING_TYPE key of a declared column type (width and unsigned taken into account)."""
    base = column["type"].lower()
    unsigned = bool(column["unsigned"])
    if base == "int":
        if unsigned:
            return "int unsigned"
        width = int(column["args"]) if column["args"] else 11
        return "int(n>=10)" if width >= 10 else "int(n<10)"
    if base == "bigint" and unsigned:
        return "bigint unsigned auto_increment" if auto_increment else "bigint unsigned"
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


def test_auto_increment_rule_is_read_from_the_dump():
    """The rule is checked against the dump's own declarations, not against the layout."""
    auto = read_auto_increment(DUMP)
    assert auto, "no AUTO_INCREMENT declaration was read"
    unsigned = {
        (table, name): key
        for table, columns in read_definitions(DUMP).items()
        for name, key in columns
        if key.startswith("bigint unsigned")
    }
    layout = {(table, c.name): c.pg_type for table, columns in STAGING_LAYOUT.items() for c in columns}
    for pair, key in unsigned.items():
        assert layout[pair] == ("bigint" if pair in auto else "numeric"), f"table {pair[0]}: column {pair[1]} breaks the rule"
    assert {pair for pair, key in unsigned.items() if key == "bigint unsigned"}, "no unsigned big integer outside a key"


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


@pytest.mark.parametrize(
    "table, column, wrong",
    [("chatbot_logs", "promoteur_id", "bigint"), ("chatbot_logs", "id", "numeric")],
)
def test_wrong_unsigned_bigint_type_is_reported(monkeypatch, table, column, wrong):
    broken = dict(STAGING_LAYOUT)
    broken[table] = tuple(c._replace(pg_type=wrong) if c.name == column else c for c in STAGING_LAYOUT[table])
    problems = layout_problems(read_definitions(DUMP), broken)
    assert len(problems) == 1 and f"table {table}: column {column}" in problems[0]


def test_dump_is_not_modified_by_tests():
    assert _sha256() == _SHA_AT_START
