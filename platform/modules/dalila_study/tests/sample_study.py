"""A fixed, invented study for the renderer tests and the golden check."""
from decimal import Decimal
from typing import Any

from modules.dalila_study.contract import (
    Study, StudyDistance, StudyIncentives, StudyLot, StudyRankRow, StudyRanking, StudyZone,
)

ZONE_CODE = 7001
LOT_ID = 4002
ZONE_NAME_FR = "Zone industrielle Exemple 2"
ZONE_NAME_AR = "منطقة الخير (ABC DEF) 12"
LOT_NUMBER = "B-17"


def _row(rank: int, lot_id: int, number: str, area: int, score: str) -> StudyRankRow:
    return StudyRankRow(
        rank=rank, lot_id=lot_id, lot_number=number, number_masked=False, zone_code=ZONE_CODE,
        zone_name_fr=ZONE_NAME_FR, zone_name_ar=ZONE_NAME_AR, zone_name_masked=False, area=area,
        score=Decimal(score), max_score=Decimal("1"))


def sample_study(**overrides: Any) -> Study:
    fields: dict[str, Any] = dict(
        subject="lot",
        zone=StudyZone(
            code=ZONE_CODE, name_fr=ZONE_NAME_FR, name_ar=ZONE_NAME_AR, name_masked=False, area_total=482150,
            area_to_develop=61300, created_year=1994, sanitized=True, sanitation_year=2008, lot_count=64,
            direct_jobs=2310),
        lot=StudyLot(lot_id=LOT_ID, lot_number=LOT_NUMBER, number_masked=False, area=3750),
        proximity=[
            StudyDistance(key="port", known=True, km=Decimal("12.45"), basis="recorded"),
            StudyDistance(key="airport", known=True, km=Decimal("38.2"), basis="recorded"),
            StudyDistance(key="station", known=False, basis="unknown"),
        ],
        services=[
            StudyDistance(key="bank", known=True, km=Decimal("4.7"), basis="recorded"),
            StudyDistance(key="other", known=True, km=Decimal("9.3"), basis="straight_line"),
        ],
        amenities=["electricity", "drinking_water", "sanitation"],
        ranking=StudyRanking(
            scope="governorate", requested_area=3000, candidates=41,
            rows=[
                _row(1, 4010, "A-03", 3000, "0.9999"), _row(2, LOT_ID, LOT_NUMBER, 3750, "0.87"),
                _row(3, 4011, "C-21", 2800, "0.81"), _row(4, 4012, "D-08", 4100, "0.7"),
                _row(5, 4013, "E-44", 5200, "0.62")],
            subject_rank=2, subject_in_top=True, weights_to_confirm=False),
        incentives=StudyIncentives(entries=[], empty=True),
        synthetic_data=False)
    fields.update(overrides)
    return Study(**fields)
