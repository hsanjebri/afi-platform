from typing import get_args

import pytest

from kernel.data_levels import (
    DATA_LEVELS,
    DataLevel,
    ModelClearance,
    clearance_allows,
    effective_level,
    highest_level,
)


def test_levels_are_the_four_in_ascending_order():
    assert get_args(DataLevel) == DATA_LEVELS
    assert DATA_LEVELS == ("public", "internal", "confidential", "personal")


def test_clearance_has_no_personal():
    assert "personal" not in get_args(ModelClearance)


def test_unlabelled_counts_as_confidential():
    assert effective_level(None) == "confidential"


def test_known_level_is_unchanged():
    for level in DATA_LEVELS:
        assert effective_level(level) == level


def test_unknown_level_raises():
    with pytest.raises(ValueError):
        effective_level("secret")


def test_highest_level():
    assert highest_level([]) == "confidential"
    assert highest_level(["public"]) == "public"
    assert highest_level(["public", None]) == "confidential"
    assert highest_level(["internal", "personal", "public"]) == "personal"


@pytest.mark.parametrize(
    ("clearance", "level", "expected"),
    [
        ("public", "public", True),
        ("public", "internal", False),
        ("public", "confidential", False),
        ("public", "personal", False),
        ("public", None, False),
        ("internal", "public", True),
        ("internal", "internal", True),
        ("internal", "confidential", False),
        ("internal", "personal", False),
        ("internal", None, False),
        ("confidential", "public", True),
        ("confidential", "internal", True),
        ("confidential", "confidential", True),
        ("confidential", "personal", False),
        ("confidential", None, True),
    ],
)
def test_clearance_boundaries(clearance, level, expected):
    assert clearance_allows(clearance, level) is expected


def test_invalid_clearance_raises():
    with pytest.raises(ValueError):
        clearance_allows("personal", "public")
    with pytest.raises(ValueError):
        clearance_allows("secret", "public")
