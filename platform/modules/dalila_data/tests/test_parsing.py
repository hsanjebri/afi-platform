"""Unit tests of the pure Dalila parsers. Every input is invented."""
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from modules.dalila_data import parsing
from modules.dalila_data.parsing import (
    ISSUE_KINDS,
    KML_MAX_CHARS,
    GeometryResult,
    parse_date,
    parse_decimal,
    parse_flag,
    parse_int,
    parse_kml,
    parse_point,
    parse_ring,
    parse_timestamp,
    parse_year,
    parse_zone_ref,
)

SQUARE = "10,40 11,40 11,41 10,41 10,40"


def unparsable(reason: str) -> GeometryResult:
    return GeometryResult("unparsable", reason, None)


# ---------------------------------------------------------------- ring


def test_ring_closed_square_is_ok():
    result = parse_ring(SQUARE)
    assert result == GeometryResult("ok", None, "POLYGON((10.0 40.0, 11.0 40.0, 11.0 41.0, 10.0 41.0, 10.0 40.0))")


def test_ring_minimum_four_tuples_is_ok():
    assert parse_ring("0.5,1 0.6,1 0.5,1.1 0.5,1").status == "ok"


def test_ring_three_tuples_is_too_few():
    assert parse_ring("0.5,1 0.6,1 0.5,1") == unparsable("too_few_points")


def test_ring_open_is_not_closed_by_us():
    assert parse_ring("10,40 11,40 11,41 10,41") == unparsable("open_ring")


def test_ring_z_in_e_notation_is_dropped():
    result = parse_ring("10,40,1e2 11,40,2.5E-3 11,41,0 10,41,-7 10,40,1e2")
    assert result.status == "ok"
    assert result.wkt == "POLYGON((10.0 40.0, 11.0 40.0, 11.0 41.0, 10.0 41.0, 10.0 40.0))"


def test_ring_z_may_differ_between_first_and_last():
    assert parse_ring("10,40,1 11,40,2 11,41,3 10,41,4 10,40,9").status == "ok"


def test_ring_mixed_two_and_three_components_is_ok():
    assert parse_ring("10,40 11,40,5 11,41 10,41,8 10,40").status == "ok"


@pytest.mark.parametrize("text", ["10,40,1,2 11,40 11,41 10,41 10,40", "10 11,40 11,41 10,41 10,40", "10,40,,5 11,40 11,41 10,41 10,40"])
def test_ring_wrong_component_count_is_bad_tuple(text):
    assert parse_ring(text) == unparsable("bad_tuple")


@pytest.mark.parametrize(
    "text",
    [
        "nan,40 11,40 11,41 10,41 nan,40",
        "inf,40 11,40 11,41 10,41 inf,40",
        "-inf,40 11,40 11,41 10,41 10,40",
        "1e999,40 11,40 11,41 10,41 10,40",
        "ten,40 11,40 11,41 10,41 10,40",
        "1_0,40 11,40 11,41 10,41 10,40",
        "10,40,nan 11,40 11,41 10,41 10,40",
        "10,, 11,40 11,41 10,41 10,40",
    ],
)
def test_ring_non_finite_or_text_is_not_numeric(text):
    assert parse_ring(text) == unparsable("not_numeric")


@pytest.mark.parametrize(
    "ring",
    [
        "180,0 180,1 179,1 180,0",
        "-180,0 -180,1 -179,1 -180,0",
        "0,90 1,90 1,89 0,90",
        "0,-90 1,-90 1,-89 0,-90",
    ],
)
def test_ring_range_limits_are_inclusive(ring):
    assert parse_ring(ring).status == "ok"


@pytest.mark.parametrize(
    "ring",
    [
        "180.0000001,0 180,1 179,1 180.0000001,0",
        "-180.0000001,0 -180,1 -179,1 -180.0000001,0",
        "0,90.0000001 1,90 1,89 0,90.0000001",
        "0,-90.0000001 1,-90 1,-89 0,-90.0000001",
    ],
)
def test_ring_just_outside_range_is_out_of_range(ring):
    assert parse_ring(ring) == unparsable("out_of_range")


def test_ring_swapped_coordinates_are_rejected_not_swapped():
    # lat 120 is impossible: the ring is refused, never reordered
    assert parse_ring("40,120 40,121 41,121 40,120") == unparsable("out_of_range")


def test_ring_z_is_not_range_checked():
    assert parse_ring("10,40,9999 11,40,9999 11,41,9999 10,40,9999").status == "ok"


@pytest.mark.parametrize("text", [None, "", "   ", "\n\t "])
def test_ring_blank_or_none_is_missing(text):
    assert parse_ring(text) == GeometryResult("missing", None, None)


def test_ring_newline_and_tab_separators():
    assert parse_ring("\n  10,40\t11,40\n11,41\t\t10,41\r\n10,40\n").wkt == parse_ring(SQUARE).wkt


def test_ring_wkt_keeps_full_precision():
    result = parse_ring("10.123456789012,40.123456789012 11,40 11,41 10.123456789012,40.123456789012")
    assert result.status == "ok"
    first = result.wkt.removeprefix("POLYGON((").split(",")[0]
    assert first == "10.123456789012 40.123456789012"
    assert float(first.split()[0]) == 10.123456789012


def test_ring_failure_carries_no_wkt():
    for text in ("1,2", "a,b c,d e,f", "181,0 0,0 0,1 181,0"):
        assert parse_ring(text).wkt is None


# ---------------------------------------------------------------- point


def test_point_from_strings_decimals_and_floats():
    expected = GeometryResult("ok", None, "POINT(10.5 36.25)")
    assert parse_point("10.5", "36.25") == expected
    assert parse_point(Decimal("10.5"), Decimal("36.25")) == expected
    assert parse_point(10.5, 36.25) == expected
    assert parse_point(" 10.5 ", "36.25 ") == expected


def test_point_keeps_twelve_decimals():
    result = parse_point("10.123456789012", "36.123456789012")
    assert result.wkt == "POINT(10.123456789012 36.123456789012)"


@pytest.mark.parametrize("lon,lat", [("", "36"), ("10", ""), (None, "36"), ("10", None), ("  ", " "), (None, None)])
def test_point_blank_is_missing(lon, lat):
    assert parse_point(lon, lat) == GeometryResult("missing", None, None)


@pytest.mark.parametrize(
    "lon,lat",
    [("0", "36"), ("10", "0"), ("0.0", "36"), ("10", "0.0"), ("0", "0"), (Decimal("0.000"), "36"), ("-0.0", "36"), (0, 36)],
)
def test_point_zero_component_is_a_placeholder(lon, lat):
    assert parse_point(lon, lat) == GeometryResult("missing", "zero_placeholder", None)


def test_point_tiny_nonzero_is_not_a_placeholder():
    assert parse_point("0.000001", "36").status == "ok"


@pytest.mark.parametrize("lon,lat", [("abc", "36"), ("10", "x"), ("nan", "36"), ("10", "inf"), ("1e999", "36"), ("1,5", "36")])
def test_point_non_numeric(lon, lat):
    assert parse_point(lon, lat) == unparsable("not_numeric")


@pytest.mark.parametrize("lon,lat", [("180", "90"), ("-180", "-90")])
def test_point_range_limits_inclusive(lon, lat):
    assert parse_point(lon, lat).status == "ok"


@pytest.mark.parametrize("lon,lat", [("180.0000001", "36"), ("-180.0000001", "36"), ("10", "90.0000001"), ("10", "-90.0000001")])
def test_point_out_of_range(lon, lat):
    assert parse_point(lon, lat) == unparsable("out_of_range")


def test_point_columns_are_not_swapped():
    # lon 36 / lat 10 is valid as given; lon 10 / lat 120 is refused, not swapped
    assert parse_point("36", "10").wkt == "POINT(36.0 10.0)"
    assert parse_point("10", "120") == unparsable("out_of_range")


# ---------------------------------------------------------------- KML

NS = 'xmlns="http://www.opengis.net/kml/2.2"'


def kml_polygon(outer: str, *inners: str) -> str:
    inner_xml = "".join(
        f"<innerBoundaryIs><LinearRing><coordinates>{ring}</coordinates></LinearRing></innerBoundaryIs>" for ring in inners
    )
    return (
        "<Polygon><outerBoundaryIs><LinearRing>"
        f"<coordinates>{outer}</coordinates></LinearRing></outerBoundaryIs>{inner_xml}</Polygon>"
    )


def kml_document(*polygons: str, ns: str = NS) -> str:
    body = "".join(f"<Placemark>{p}</Placemark>" for p in polygons)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<kml {ns}><Document>{body}</Document></kml>'


BIG = "0,0 10,0 10,10 0,10 0,0"
HOLE = "2,2 4,2 4,4 2,4 2,2"
OTHER = "20,20 21,20 21,21 20,21 20,20"


def test_kml_namespaced_polygon_with_hole():
    result = parse_kml(kml_document(kml_polygon(BIG, HOLE)))
    assert result.status == "ok"
    assert result.wkt == (
        "MULTIPOLYGON(((0.0 0.0, 10.0 0.0, 10.0 10.0, 0.0 10.0, 0.0 0.0), "
        "(2.0 2.0, 4.0 2.0, 4.0 4.0, 2.0 4.0, 2.0 2.0)))"
    )


def test_kml_without_namespace_is_accepted():
    assert parse_kml(kml_document(kml_polygon(BIG), ns="")).status == "ok"


def test_kml_two_polygons_two_parts():
    result = parse_kml(kml_document(kml_polygon(BIG), kml_polygon(OTHER)))
    assert result.status == "ok"
    assert result.wkt.startswith("MULTIPOLYGON(((")
    assert result.wkt.count(")), ((") == 1


def test_kml_polygon_inside_multigeometry_is_collected():
    body = f"<MultiGeometry>{kml_polygon(BIG)}{kml_polygon(OTHER)}</MultiGeometry>"
    result = parse_kml(f'<kml {NS}><Placemark>{body}</Placemark></kml>')
    assert result.status == "ok"
    assert result.wkt.count(")), ((") == 1


def test_kml_ring_whitespace_and_altitude():
    result = parse_kml(kml_document(kml_polygon("\n 0,0,5\n 10,0,5\n 10,10,5 0,10,5\n 0,0,5\n")))
    assert result.wkt == "MULTIPOLYGON(((0.0 0.0, 10.0 0.0, 10.0 10.0, 0.0 10.0, 0.0 0.0)))"


@pytest.mark.parametrize(
    "prefix",
    [
        '<!DOCTYPE kml [<!ENTITY a "x">]>',
        "<!DOCTYPE kml>",
        "<!doctype kml>",
        '<!ENTITY a "x">',
    ],
)
def test_kml_doctype_or_entity_is_unsafe(prefix):
    assert parse_kml(prefix + kml_document(kml_polygon(BIG))) == unparsable("unsafe_xml")


def test_kml_entity_hidden_in_a_comment_or_deep_is_still_refused():
    text = kml_document(kml_polygon(BIG)).replace("</Document>", "<!-- <!ENTITY x 'y'> --></Document>")
    assert parse_kml(text) == unparsable("unsafe_xml")


def test_kml_size_limit_is_inclusive():
    base = kml_document(kml_polygon(BIG))
    padding = "<!--" + "a" * (KML_MAX_CHARS - len(base) - 7) + "-->"  # "<!--" + "-->" = 7 chars
    at_limit = base.replace("</Document>", padding + "</Document>")
    assert len(at_limit) == KML_MAX_CHARS
    assert parse_kml(at_limit).status == "ok"
    over = at_limit.replace("</Document>", " </Document>")
    assert len(over) == KML_MAX_CHARS + 1
    assert parse_kml(over) == unparsable("too_large")


def test_kml_point_only_document_has_no_polygon():
    text = f"<kml {NS}><Placemark><Point><coordinates>10,40</coordinates></Point></Placemark></kml>"
    assert parse_kml(text) == unparsable("no_polygon")


def test_kml_open_inner_ring_makes_the_whole_value_open_ring():
    result = parse_kml(kml_document(kml_polygon(BIG, "2,2 4,2 4,4 2,4")))
    assert result == unparsable("open_ring")


def test_kml_bad_ring_reasons_pass_through():
    assert parse_kml(kml_document(kml_polygon("0,0 10,0 0,0"))) == unparsable("too_few_points")
    assert parse_kml(kml_document(kml_polygon("0,0 10,0 10,10 200,10 0,0"))) == unparsable("out_of_range")
    assert parse_kml(kml_document(kml_polygon("0,0 a,0 10,10 0,10 0,0"))) == unparsable("not_numeric")
    assert parse_kml(kml_document(kml_polygon("0 10,0 10,10 0,10 0,0"))) == unparsable("bad_tuple")


def test_kml_one_bad_polygon_spoils_the_value():
    assert parse_kml(kml_document(kml_polygon(BIG), kml_polygon("0,0 1,0 1,1"))) == unparsable("too_few_points")


def test_kml_empty_or_missing_rings():
    assert parse_kml(kml_document(kml_polygon("  "))) == unparsable("empty_ring")
    no_outer = f"<kml {NS}><Polygon></Polygon></kml>"
    assert parse_kml(no_outer) == unparsable("no_outer_ring")


def _raw_polygon(*boundaries: str) -> str:
    return f"<Placemark><Polygon>{''.join(boundaries)}</Polygon></Placemark>"


def _boundary(tag: str, *rings: str) -> str:
    body = "".join(f"<LinearRing><coordinates>{ring}</coordinates></LinearRing>" for ring in rings)
    return f"<{tag}>{body}</{tag}>"


def test_kml_two_outer_boundaries_are_not_truncated():
    text = kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG), _boundary("outerBoundaryIs", OTHER)))
    assert parse_kml(text) == unparsable("multiple_outer_rings")


def test_kml_boundary_with_two_rings_is_not_truncated():
    outer_two = kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG, OTHER)))
    assert parse_kml(outer_two) == unparsable("multiple_boundary_rings")
    inner_two = kml_document(_raw_polygon(
        _boundary("outerBoundaryIs", BIG), _boundary("innerBoundaryIs", HOLE, "6,6 8,6 8,8 6,8 6,6")))
    assert parse_kml(inner_two) == unparsable("multiple_boundary_rings")


def test_kml_empty_inner_boundary_is_unparsable_not_skipped():
    text = kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG), "<innerBoundaryIs></innerBoundaryIs>"))
    assert parse_kml(text) == unparsable("empty_boundary")
    with_hole = kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG), _boundary("innerBoundaryIs", HOLE)))
    assert parse_kml(with_hole).status == "ok"


@pytest.mark.parametrize("text", ["<kml><Document></kml>", "not xml at all", "<kml>", "<a></b>"])
def test_kml_malformed_xml_is_unparsable(text):
    assert parse_kml(text) == unparsable("bad_xml")


@pytest.mark.parametrize("text", [None, "", "  \n"])
def test_kml_blank_is_missing(text):
    assert parse_kml(text) == GeometryResult("missing", None, None)


# ---------------------------------------------------------------- scalars


def test_zone_ref_digits_become_an_integer():
    assert parse_zone_ref("000123") == (123, None)
    assert parse_zone_ref("7") == (7, None)
    assert parse_zone_ref("007") == (7, None)
    assert parse_zone_ref("0") == (0, None)


@pytest.mark.parametrize("text", ["12a", "", " ", " 7", "7 ", "7\n", "-7", "+7", "7.0", "1_0", "٣", "²", None])
def test_zone_ref_other_text_is_not_numeric(text):
    assert parse_zone_ref(text) == (None, "zone_ref_not_numeric")


@pytest.mark.parametrize(
    "text,expected",
    [("0", False), ("f", False), ("false", False), ("1", True), ("t", True), ("true", True), ("TRUE", True), (" F ", False)],
)
def test_flag_accepted_values(text, expected):
    assert parse_flag(text) == parsing.ValueResult(expected, None)


@pytest.mark.parametrize("text", ["2", "-1", "yes", "no", "oui", "01", "10", "tru", "y"])
def test_flag_other_values_are_bad_flag(text):
    assert parse_flag(text) == parsing.ValueResult(None, "bad_flag")


@pytest.mark.parametrize("text", [None, "", "  "])
def test_flag_and_year_blank_is_none_without_issue(text):
    assert parse_flag(text) == parsing.ValueResult(None, None)
    assert parse_year(text) == parsing.ValueResult(None, None)


def test_year_exactly_four_digits():
    assert parse_year("2026") == parsing.ValueResult(2026, None)
    assert parse_year(" 1999 ") == parsing.ValueResult(1999, None)


@pytest.mark.parametrize("text", ["202", "20a6", "20266", "-202", "20.6", "٢٠٢٦"])
def test_year_other_text_is_bad_year(text):
    assert parse_year(text) == parsing.ValueResult(None, "bad_year")


def test_int_and_decimal():
    assert parse_int("42") == parsing.ValueResult(42, None)
    assert parse_int("-3") == parsing.ValueResult(-3, None)
    assert parse_int("007") == parsing.ValueResult(7, None)
    assert parse_int("") == parsing.ValueResult(None, None)
    for text in ("1.0", "x", "1_0", "1e3"):
        assert parse_int(text) == parsing.ValueResult(None, "not_numeric")
    assert parse_decimal("12.50") == parsing.ValueResult(Decimal("12.50"), None)
    assert parse_decimal(None) == parsing.ValueResult(None, None)
    for text in ("nan", "inf", "-Infinity", "1,5", "abc", "1_0"):
        assert parse_decimal(text) == parsing.ValueResult(None, "not_numeric")


def test_date_strict():
    assert parse_date("2026-02-28") == parsing.ValueResult(date(2026, 2, 28), None)
    assert parse_date("") == parsing.ValueResult(None, None)
    for text in ("2026-02-30", "0000-00-00", "2026-13-01", "26-01-01", "2026/01/01", "2026-01-01 00:00:00", "x"):
        assert parse_date(text) == parsing.ValueResult(None, "bad_date")


def test_timestamp_with_offset_is_converted_to_utc():
    expected = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert parse_timestamp("2026-01-01 00:00:00+00") == parsing.ValueResult(expected, None)
    assert parse_timestamp("2026-01-01T00:00:00Z").value == expected
    assert parse_timestamp("2026-01-01 01:00:00+01:00").value == expected
    assert parse_timestamp("2026-01-01 05:30:00+0530").value == expected
    assert parse_timestamp("2025-12-31 19:00:00-05").value == expected
    for text in ("2026-01-01 01:00:00+01:00", "2025-12-31 19:00:00-05", "2026-01-01 05:30:00+0530"):
        assert parse_timestamp(text).value.utcoffset() == timedelta(0)


def test_timestamp_without_zone_is_taken_as_utc_and_keeps_fraction():
    result = parse_timestamp("2026-01-01 00:00:00.250000")
    assert result.value == datetime(2026, 1, 1, 0, 0, 0, 250000, tzinfo=timezone.utc)
    assert result.value.utcoffset() == timedelta(0)


def test_timestamp_invalid_and_blank():
    assert parse_timestamp("") == parsing.ValueResult(None, None)
    assert parse_timestamp(None) == parsing.ValueResult(None, None)
    for text in ("0000-00-00 00:00:00", "2026-01-01", "2026-02-30 00:00:00", "2026-01-01 24:00:00", "yesterday", "2026-01-01 00:00"):
        assert parse_timestamp(text) == parsing.ValueResult(None, "bad_timestamp")


# ---------------------------------------------------------------- kinds


def test_every_reason_the_parsers_report_is_a_listed_kind():
    outcomes = [
        parse_ring("1,2 3,4 1,2"),
        parse_ring("1,2 3,4 5 1,2"),
        parse_ring("a,b c,d e,f g,h"),
        parse_ring("200,0 1,0 1,1 200,0"),
        parse_ring("1,2 3,4 5,6 7,8"),
        parse_point("a", "b"),
        parse_point("0", "1"),
        parse_point("200", "1"),
        parse_kml("<!DOCTYPE x>"),
        parse_kml("<x"),
        parse_kml("<kml/>"),
        parse_kml("<kml><Polygon/></kml>"),
        parse_kml(kml_document(kml_polygon(" "))),
        parse_kml(kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG, OTHER)))),
        parse_kml(kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG), _boundary("outerBoundaryIs", OTHER)))),
        parse_kml(kml_document(_raw_polygon(_boundary("outerBoundaryIs", BIG), "<innerBoundaryIs/>"))),
        parse_kml("x" * (KML_MAX_CHARS + 1)),
    ]
    reasons = {o.reason for o in outcomes}
    assert None not in reasons
    assert reasons <= ISSUE_KINDS
    issues = {
        parse_flag("2").issue,
        parse_year("1").issue,
        parse_date("x").issue,
        parse_timestamp("x").issue,
        parse_int("x").issue,
        parse_decimal("x").issue,
        parse_zone_ref("x")[1],
    }
    assert issues <= ISSUE_KINDS
    assert {"zone_ref_collision", "zone_ref_unknown", "staging_type_differs"} <= ISSUE_KINDS
    assert all(re.fullmatch(r"[a-z_]+", kind) for kind in ISSUE_KINDS)
