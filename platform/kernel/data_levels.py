"""Data levels shared by every module that labels or gates data.

Four levels, in ascending order of sensitivity: public, internal, confidential, personal.
Anything unlabelled counts as confidential (fail closed). A model is never cleared for
personal data: personal data is removed before any model call, so `ModelClearance` has
no `personal` value.
"""
from collections.abc import Iterable
from typing import Literal, get_args

DataLevel = Literal["public", "internal", "confidential", "personal"]
ModelClearance = Literal["public", "internal", "confidential"]

DATA_LEVELS: tuple[DataLevel, ...] = ("public", "internal", "confidential", "personal")
UNLABELLED_LEVEL: DataLevel = "confidential"


def effective_level(level: DataLevel | None) -> DataLevel:
    """The level to enforce: unlabelled (None) is confidential; unknown values are rejected."""
    if level is None:
        return UNLABELLED_LEVEL
    if level not in DATA_LEVELS:
        raise ValueError(f"unknown data level: {level!r}")
    return level


def highest_level(levels: Iterable[DataLevel | None]) -> DataLevel:
    """The most sensitive effective level; an empty input counts as unlabelled."""
    effective = [effective_level(level) for level in levels]
    if not effective:
        return UNLABELLED_LEVEL
    return max(effective, key=DATA_LEVELS.index)


def clearance_allows(clearance: ModelClearance, level: DataLevel | None) -> bool:
    """True iff the effective level is at or below the clearance."""
    if clearance not in get_args(ModelClearance):
        raise ValueError(f"unknown model clearance: {clearance!r}")
    return DATA_LEVELS.index(effective_level(level)) <= DATA_LEVELS.index(clearance)
