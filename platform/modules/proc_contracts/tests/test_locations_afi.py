"""Zone proposals on AFI's real tracking table (#51). Real-data only: skipped without AFI's files."""
import json

import pytest

from modules.proc_contracts.locations import locate

pytestmark = pytest.mark.afi_data


@pytest.fixture(scope="module")
def objects(afi_real_data):
    rows = json.loads((afi_real_data.clean_dir / "tenders_2026.json").read_text(encoding="utf-8"))
    first: dict[int, str] = {}
    for r in rows:
        first.setdefault(r["n"], r.get("object") or "")
    return first


def test_counts_of_proposals_on_the_2026_table(objects):
    """As of 27 Nov 2026: 38 tenders, 25 name an industrial zone, 8 also name the governorate."""
    hints = {n: locate(o) for n, o in objects.items()}
    assert len(hints) == 38
    assert sum(h.zone is not None for h in hints.values()) == 25
    assert sum(h.governorate is not None for h in hints.values()) == 8


def test_the_agency_name_is_never_read_as_a_zone(objects):
    """"الوكالة العقارية الصناعية" contains the word الصناعية: purchases for the agency get no zone."""
    agency_only = {n: o for n, o in objects.items() if "العقارية الصناعية" in o and "منطقة" not in o and "مناطق" not in o}
    assert agency_only, "expected agency purchases in the table"
    assert all(locate(o).zone is None for o in agency_only.values())


def test_proposals_are_short_and_clean(objects):
    for o in objects.values():
        h = locate(o)
        for value in (h.zone, h.governorate):
            if value is None:
                continue
            assert 1 <= len(value.split()) <= 4
            assert not any(ch in value for ch in "()،,.")
            assert not value.startswith(("من ", "و ")) and not value.endswith((" من", " و"))
