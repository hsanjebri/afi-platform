"""dalila_tools provenance: one data version per result, and the citations of rows and counts."""
from collections.abc import Callable, Collection
from typing import TypeVar

from modules.dalila_tools import service
from modules.dalila_tools.models import (
    MAX_LISTED_ROWS, AggregateRef, CountSource, DataChanged, DataNotImported, DataVersion, RowRef, SourceTable,
)

T = TypeVar("T")


def _version() -> DataVersion:
    try:
        report = service.reads().last_import()
    except RuntimeError as exc:
        # dalila_data raises a plain RuntimeError when its schema was never migrated: that is "no import" too,
        # so the map routes answer their documented 503 instead of a 500 (any other RuntimeError propagates)
        if "is not migrated" in str(exc):
            raise DataNotImported("the Dalila data schema is not migrated") from None
        raise
    if report is None:
        raise DataNotImported("no Dalila import is recorded")
    return DataVersion(run_id=report.run_id, content_digest=report.content_sha256, finished_at=report.finished_at)


def read_consistently(fn: Callable[[], T]) -> tuple[T, DataVersion]:
    """Run `fn` between two reads of the import record; on a change in between, run once more, then DataChanged.

    An exception from `fn` is checked the same way: with the data version changed it counts as a change (rerun),
    with the version unchanged it propagates as it is.
    """
    for attempt in range(2):
        before = _version()
        try:
            value = fn()
        except Exception:
            if _version().run_id == before.run_id:
                raise
            continue
        after = _version()
        if after.run_id == before.run_id:
            return value, before
    raise DataChanged("the Dalila data changed twice while reading")


def row_ref(table: SourceTable, column: str, value: object) -> RowRef:
    return RowRef(table=table, column=column, value=str(value))


def aggregate(table: SourceTable, filter_words: str, count: int) -> CountSource:
    """A count whose rows the data module does not return: a stated aggregate citation."""
    return CountSource(aggregate=AggregateRef(table=table, filter=filter_words, count=count))


def count_source(table: SourceTable, column: str, values: Collection[object], filter_words: str) -> CountSource:
    """The citation of a count: the rows for 1 to MAX_LISTED_ROWS values, otherwise an aggregate."""
    if 1 <= len(values) <= MAX_LISTED_ROWS:
        return CountSource(rows=[row_ref(table, column, value) for value in values])
    return aggregate(table, filter_words, len(values))
