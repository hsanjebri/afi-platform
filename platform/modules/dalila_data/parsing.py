"""Pure parsers for the Dalila dump: geometry, flags, years, dates, zone references.

Nothing here touches a database. Nothing is guessed or repaired: an input that cannot be parsed
returns a documented outcome (a status and a reason, or an issue kind), never a corrected value.
"""
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from modules.dalila_data.contract import GeometryStatus

KML_MAX_CHARS = 5_000_000
MIN_RING_POINTS = 4

# Reasons of a geometry result and issue kinds of the build, in one list (kept sorted by the frozenset).
ISSUE_KINDS: frozenset[str] = frozenset(
    {
        # ring, point and KML reasons
        "bad_tuple",
        "not_numeric",
        "out_of_range",
        "too_few_points",
        "open_ring",
        "zero_placeholder",
        "unsafe_xml",
        "too_large",
        "bad_xml",
        "no_polygon",
        "no_outer_ring",
        "empty_ring",
        "multiple_outer_rings",
        "multiple_boundary_rings",
        "empty_boundary",
        # value parsers
        "bad_flag",
        "bad_year",
        "bad_date",
        "bad_timestamp",
        # zone references and staging checks
        "zone_ref_not_numeric",
        "zone_ref_unknown",
        "zone_ref_collision",
        "staging_type_differs",
    }
)


@dataclass(frozen=True)
class GeometryResult:
    status: GeometryStatus
    reason: str | None = None
    wkt: str | None = None


@dataclass(frozen=True)
class ValueResult[T]:
    """A parsed scalar. `value` None with `issue` None means blank; `issue` set means unparsable."""

    value: T | None = None
    issue: str | None = None


_NUMBER = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_INTEGER = re.compile(r"[+-]?[0-9]+")
_DIGITS = re.compile(r"[0-9]+")
_YEAR = re.compile(r"[0-9]{4}")
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}(?::?[0-9]{2})?)?"
)
_FLAGS = {"0": False, "f": False, "false": False, "1": True, "t": True, "true": True}

_Point = tuple[float, float]


def _blank(text: str | None) -> bool:
    return text is None or not text.strip()


def _float(text: str) -> float | None:
    """A finite float from plain decimal or e-notation text; nan, inf, underscores, words give None."""
    if not _NUMBER.fullmatch(text):
        return None
    value = float(text)
    return value if math.isfinite(value) else None


def _in_range(lon: float, lat: float) -> bool:
    return -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0


def _fail(reason: str) -> GeometryResult:
    return GeometryResult("unparsable", reason)


def _ring_points(text: str) -> list[_Point] | str:
    """Points of a non-blank ring (Z dropped), or the reason it is unparsable. Nothing is repaired."""
    points: list[_Point] = []
    for token in text.split():
        parts = token.split(",")
        if len(parts) not in (2, 3):
            return "bad_tuple"
        numbers = [_float(part) for part in parts]
        if any(number is None for number in numbers):
            return "not_numeric"
        lon, lat = numbers[0], numbers[1]
        if not _in_range(lon, lat):  # type: ignore[arg-type]
            return "out_of_range"
        points.append((lon, lat))  # type: ignore[arg-type]
    if len(points) < MIN_RING_POINTS:
        return "too_few_points"
    if points[0] != points[-1]:
        return "open_ring"
    return points


def _ring_wkt(points: list[_Point]) -> str:
    return "(" + ", ".join(f"{repr(x)} {repr(y)}" for x, y in points) + ")"


def parse_ring(text: str | None) -> GeometryResult:
    """A closed ring of whitespace-separated `lon,lat[,z]` tuples as `POLYGON((...))`."""
    if _blank(text):
        return GeometryResult("missing")
    result = _ring_points(text)  # type: ignore[arg-type]
    if isinstance(result, str):
        return _fail(result)
    return GeometryResult("ok", None, f"POLYGON({_ring_wkt(result)})")


def _decimal(value: Any) -> Decimal | None:
    """A finite Decimal from a string, Decimal, int or float; anything else gives None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, (int, float)):
        number = Decimal(repr(value))
    elif isinstance(value, str):
        text = value.strip()
        if not _NUMBER.fullmatch(text):
            return None
        number = Decimal(text)
    else:
        return None
    return number if number.is_finite() else None


def parse_point(lon: Any, lat: Any) -> GeometryResult:
    """`POINT(lon lat)` from two strings or numbers; columns are read as their names say."""
    if lon is None or lat is None or (isinstance(lon, str) and not lon.strip()) or (
        isinstance(lat, str) and not lat.strip()
    ):
        return GeometryResult("missing")
    lon_number, lat_number = _decimal(lon), _decimal(lat)
    if lon_number is None or lat_number is None:
        return _fail("not_numeric")
    if lon_number == 0 or lat_number == 0:
        return GeometryResult("missing", "zero_placeholder")
    lon_float, lat_float = float(lon_number), float(lat_number)
    if not (math.isfinite(lon_float) and math.isfinite(lat_float)):
        return _fail("not_numeric")
    if not _in_range(lon_float, lat_float):
        return _fail("out_of_range")
    return GeometryResult("ok", None, f"POINT({repr(lon_float)} {repr(lat_float)})")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == name]


def _boundary_rings(boundary: ET.Element) -> list[str]:
    """The `coordinates` text of every LinearRing of a boundary element (an absent `coordinates` counts as empty)."""
    rings = []
    for ring in _children(boundary, "LinearRing"):
        coordinates = _children(ring, "coordinates")
        rings.append((coordinates[0].text or "") if coordinates else "")
    return rings


def parse_kml(text: str | None) -> GeometryResult:
    """Every `Polygon` of a KML document (namespace ignored) as one `MULTIPOLYGON(...)`."""
    if _blank(text):
        return GeometryResult("missing")
    if len(text) > KML_MAX_CHARS:  # type: ignore[arg-type]
        return _fail("too_large")
    lowered = text.lower()  # type: ignore[union-attr]
    if "<!doctype" in lowered or "<!entity" in lowered:
        return _fail("unsafe_xml")
    try:
        root = ET.fromstring(text.strip())  # type: ignore[union-attr]
    except ET.ParseError:
        return _fail("bad_xml")
    polygons = [element for element in root.iter() if _local(element.tag) == "Polygon"]
    if not polygons:
        return _fail("no_polygon")
    parts: list[str] = []
    for polygon in polygons:
        outer_boundaries = _children(polygon, "outerBoundaryIs")
        if not outer_boundaries or not _boundary_rings(outer_boundaries[0]):
            return _fail("no_outer_ring")
        if len(outer_boundaries) > 1:
            return _fail("multiple_outer_rings")
        rings: list[str] = []
        for boundary in outer_boundaries + _children(polygon, "innerBoundaryIs"):
            found = _boundary_rings(boundary)
            if not found:
                return _fail("empty_boundary")
            if len(found) > 1:
                return _fail("multiple_boundary_rings")
            rings += found
        wkts: list[str] = []
        for ring in rings:
            if _blank(ring):
                return _fail("empty_ring")
            points = _ring_points(ring)
            if isinstance(points, str):
                return _fail(points)
            wkts.append(_ring_wkt(points))
        parts.append("(" + ", ".join(wkts) + ")")
    return GeometryResult("ok", None, "MULTIPOLYGON(" + ", ".join(parts) + ")")


def parse_int(text: str | None) -> ValueResult[int]:
    """An optionally signed integer; blank is None; anything else is `not_numeric`."""
    if _blank(text):
        return ValueResult()
    stripped = text.strip()  # type: ignore[union-attr]
    if not _INTEGER.fullmatch(stripped):
        return ValueResult(None, "not_numeric")
    return ValueResult(int(stripped))


def parse_decimal(text: str | None) -> ValueResult[Decimal]:
    """A finite decimal; blank is None; nan, inf and words are `not_numeric`."""
    if _blank(text):
        return ValueResult()
    number = _decimal(text.strip())  # type: ignore[union-attr]
    if number is None:
        return ValueResult(None, "not_numeric")
    return ValueResult(number)


def parse_flag(text: str | None) -> ValueResult[bool]:
    """`0`, `1`, `t`, `f`, `true`, `false` (any case); blank is None; anything else is `bad_flag`."""
    if _blank(text):
        return ValueResult()
    flag = _FLAGS.get(text.strip().lower())  # type: ignore[union-attr]
    if flag is None:
        return ValueResult(None, "bad_flag")
    return ValueResult(flag)


def parse_year(text: str | None) -> ValueResult[int]:
    """Exactly four digits; blank is None; anything else is `bad_year`."""
    if _blank(text):
        return ValueResult()
    stripped = text.strip()  # type: ignore[union-attr]
    if not _YEAR.fullmatch(stripped):
        return ValueResult(None, "bad_year")
    return ValueResult(int(stripped))


def parse_date(text: str | None) -> ValueResult[date]:
    """A strict `YYYY-MM-DD` calendar date; blank is None; anything else (`0000-00-00` too) is `bad_date`."""
    if _blank(text):
        return ValueResult()
    stripped = text.strip()  # type: ignore[union-attr]
    match = _DATE.fullmatch(stripped)
    if not match:
        return ValueResult(None, "bad_date")
    try:
        return ValueResult(date(int(match[1]), int(match[2]), int(match[3])))
    except ValueError:
        return ValueResult(None, "bad_date")


def parse_timestamp(text: str | None) -> ValueResult[datetime]:
    """`YYYY-MM-DD hh:mm:ss[.f][zone]` as an aware UTC datetime; no zone means UTC; blank is None."""
    if _blank(text):
        return ValueResult()
    stripped = text.strip()  # type: ignore[union-attr]
    if not _TIMESTAMP.fullmatch(stripped):
        return ValueResult(None, "bad_timestamp")
    try:
        parsed = datetime.fromisoformat(stripped)
    except ValueError:
        return ValueResult(None, "bad_timestamp")
    if parsed.tzinfo is None:
        return ValueResult(parsed.replace(tzinfo=timezone.utc))
    return ValueResult(parsed.astimezone(timezone.utc))


def parse_zone_ref(text: str | None) -> tuple[int | None, str | None]:
    """All ASCII digits become an integer (`000123` is 123); anything else, blank included, is
    `(None, "zone_ref_not_numeric")`. The text is not trimmed or normalised."""
    if text is not None and _DIGITS.fullmatch(text):
        return int(text), None
    return None, "zone_ref_not_numeric"
