import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from modules.dalila_study.contract import (
    MAX_LOT_ID, MAX_ZONE_CODE, Study, StudyIncentives, StudyRanking, StudyRequest, StudyZone,
)

FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
FONT_SHA256 = "ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280"


def _study(*, synthetic: bool, weights_to_confirm: bool) -> Study:
    return Study(
        subject="zone",
        zone=StudyZone(code=1, name_masked=False, sanitized=False, lot_count=0),
        ranking=StudyRanking(scope="zone", candidates=0, weights_to_confirm=weights_to_confirm),
        incentives=StudyIncentives(empty=True),
        synthetic_data=synthetic)


def test_request_needs_exactly_one_subject():
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr")
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", lot_id=1, zone_code=1)
    assert StudyRequest(lang="fr", lot_id=1).zone_code is None
    assert StudyRequest(lang="fr", zone_code=1).lot_id is None


def test_request_bounds():
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", lot_id=-1)
    assert StudyRequest(lang="fr", lot_id=0).lot_id == 0
    assert StudyRequest(lang="fr", lot_id=MAX_LOT_ID).lot_id == MAX_LOT_ID
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", lot_id=MAX_LOT_ID + 1)
    assert StudyRequest(lang="fr", zone_code=MAX_LOT_ID + 1).zone_code == MAX_LOT_ID + 1
    assert StudyRequest(lang="fr", zone_code=MAX_ZONE_CODE).zone_code == MAX_ZONE_CODE
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", zone_code=MAX_ZONE_CODE + 1)
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", zone_code=1, requested_area=0)
    assert StudyRequest(lang="fr", zone_code=1, requested_area=1).requested_area == 1
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", zone_code=1, requested_area=MAX_LOT_ID + 1)


def test_request_language_closed():
    with pytest.raises(ValidationError):
        StudyRequest(lang="de", zone_code=1)
    for lang in ("fr", "ar", "en"):
        assert StudyRequest(lang=lang, zone_code=1).lang == lang


def test_models_are_frozen_and_closed():
    with pytest.raises(ValidationError):
        StudyRequest(lang="fr", zone_code=1, extra=1)
    with pytest.raises(ValidationError):
        StudyZone(code=1, name_masked=False, sanitized=False, lot_count=0, extra=1)
    request = StudyRequest(lang="fr", zone_code=1)
    with pytest.raises(ValidationError):
        request.lang = "en"


def test_simulated_flags():
    both = _study(synthetic=True, weights_to_confirm=False)
    assert both.footer_simulated and both.ranking_simulated
    weights_only = _study(synthetic=False, weights_to_confirm=True)
    assert weights_only.ranking_simulated and not weights_only.footer_simulated
    neither = _study(synthetic=False, weights_to_confirm=False)
    assert not neither.footer_simulated and not neither.ranking_simulated


def test_font_is_the_pinned_file():
    digest = hashlib.sha256((FONT_DIR / "DejaVuSans.ttf").read_bytes()).hexdigest()
    assert digest == FONT_SHA256
    assert (FONT_DIR / "LICENSE-DejaVu.txt").is_file()
