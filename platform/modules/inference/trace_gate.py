"""The text gate of the Langfuse export (#20): pure, no I/O, no model.

Text goes to Langfuse only when every condition holds; the first that fails fixes the status:
(1) level at most internal; (2) destination not local (a local call is sent unredacted, so there is no
redacted wire to export); (3) the request carries no known person and no known value at all (a known name
inside a longer word or split over two strings cannot be matched reliably, so any known value refuses);
(4) the redaction of every string in `protection.scan_set` (each alone, joined with a space, joined with
nothing) finds no personal data. Stricter instead of cleverer. Facts come from code: nothing here asks a model.
"""
from collections.abc import Sequence
from typing import Literal

from modules.guards.contract import redact_personal_data
from modules.inference.protection import scan_set

TextStatus = Literal["exported", "known_values_present", "local_unredacted", "level_too_high",
                     "output_withheld", "not_applicable"]
TEXT_STATUSES: tuple[str, ...] = ("exported", "known_values_present", "local_unredacted", "level_too_high",
                                  "output_withheld", "not_applicable")
EXPORTABLE_LEVELS = ("public", "internal")


def _finds_personal_data(texts: Sequence[str]) -> bool:
    return any(sum(redact_personal_data(t, []).removed.values()) for t in scan_set(texts, (), ()))


def decide_text(*, level: str, local: bool, known_values: Sequence[str], persons: Sequence[str],
                texts: Sequence[str]) -> TextStatus:
    """`exported` when `texts` may be sent to Langfuse, else the reason they may not."""
    if level not in EXPORTABLE_LEVELS:
        return "level_too_high"
    if local:
        return "local_unredacted"
    if any(v for v in known_values) or any(p for p in persons):
        return "known_values_present"
    if _finds_personal_data(texts):
        return "output_withheld"
    return "exported"
