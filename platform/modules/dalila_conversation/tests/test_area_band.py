"""area_band: the surface asked for becomes one of six coded bands; the number itself never leaves the module."""
import pytest

from modules.dalila_conversation.contract import (
    AREA_BAND_EDGES, AREA_BANDS, MAX_REQUESTED_AREA, area_band,
)


@pytest.mark.parametrize("area, band", [
    (None, "unknown"),
    (0, "unknown"),
    (-5, "unknown"),
    (1, "lt_1000"),
    (999, "lt_1000"),
    (1000, "1000_4999"),
    (4999, "1000_4999"),
    (5000, "5000_19999"),
    (19999, "5000_19999"),
    (20000, "20000_99999"),
    (99999, "20000_99999"),
    (100000, "ge_100000"),
    (MAX_REQUESTED_AREA, "ge_100000"),
])
def test_boundaries(area, band):
    assert area_band(area) == band


def test_edges_strictly_increasing():
    assert all(low < high for low, high in zip(AREA_BAND_EDGES, AREA_BAND_EDGES[1:]))


def test_band_names_follow_the_edges():
    """The names are written from the edges, so a changed edge cannot leave a stale name behind."""
    names = ["lt_%d" % AREA_BAND_EDGES[0]]
    names += [f"{low}_{high - 1}" for low, high in zip(AREA_BAND_EDGES, AREA_BAND_EDGES[1:])]
    names.append(f"ge_{AREA_BAND_EDGES[-1]}")
    assert tuple(names) + ("unknown",) == AREA_BANDS


def test_every_band_reachable():
    reached = {area_band(area) for area in (None, 1, *AREA_BAND_EDGES, MAX_REQUESTED_AREA)}
    assert reached == set(AREA_BANDS)


def test_every_edge_opens_the_band_above():
    for edge in AREA_BAND_EDGES:
        assert area_band(edge - 1) != area_band(edge)
