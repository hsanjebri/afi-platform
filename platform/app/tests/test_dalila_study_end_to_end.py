"""The study of a synthetic lot and zone, composed from a migrated temporary database and rendered in three languages."""
import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.dalila_data import contract as data
from modules.dalila_data.synthetic import SENTINEL
from modules.dalila_study import contract
from modules.dalila_study.contract import StudyRequest
from modules.dalila_study.tests.pdf_text import extract_text, normalise
from modules.dalila_tools import service as tools_service

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

ZONE = 1
LOT = 1
LANGS = ("fr", "ar", "en")


@pytest.fixture(scope="module")
def world():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            report = data.load_synthetic(engine)
        finally:
            engine.dispose()
        cfg, ref = tools_service.config()
        services = cfg.services.model_copy(update={
            "categories": sorted({*cfg.services.categories, "school", "hospital", "port"}),
            "plausibility_box": cfg.services.plausibility_box.model_copy(
                update={"min_lon": -1.0, "max_lon": 3.0, "min_lat": -1.0, "max_lat": 3.0})})
        with configured_database(url), tools_service.use_config(cfg.model_copy(update={"services": services}), ref):
            yield report


def _has_arabic(value: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in value)


def _printed(fr: str | None, ar: str | None, masked: bool, lang: str) -> str | None:
    """The zone name the renderer prints in this language, or None when the code stands in."""
    if masked:
        return None
    if lang == "ar":
        return ar or fr or None
    return fr if fr and not _has_arabic(fr) else None


def _printed_names(request: StudyRequest) -> list[str]:
    study = contract.compose_study(request)
    names = [_printed(study.zone.name_fr, study.zone.name_ar, study.zone.name_masked, request.lang)]
    names += [_printed(r.zone_name_fr, r.zone_name_ar, r.zone_name_masked, request.lang) for r in study.ranking.rows]
    return [name for name in names if name]


@pytest.mark.parametrize("subject", [{"zone_code": ZONE}, {"lot_id": LOT}])
@pytest.mark.parametrize("lang", LANGS)
def test_study_pdf_on_synthetic_data(world, subject, lang):
    request = StudyRequest(**subject, lang=lang, requested_area=400)
    file = contract.study_pdf(request)
    assert file.content.startswith(b"%PDF-") and file.media_type == "application/pdf" and file.simulated
    text = normalise(extract_text(file.content))
    footer = {"fr": "simulé", "ar": "محاكاة", "en": "simulated"}[lang]
    assert footer in text
    assert file.content == contract.study_pdf(request).content

    names = _printed_names(request)
    assert names, "the synthetic zone names are publishable and must be printed"
    remaining = text
    removed = 0
    for name in sorted(set(names), key=len, reverse=True):
        needle = normalise(name)
        removed += remaining.count(needle)
        remaining = remaining.replace(needle, "")
    assert removed == len(names)
    assert SENTINEL not in remaining


def test_synthetic_footer_and_ranking_label_in_study(world):
    study = contract.compose_study(StudyRequest(zone_code=ZONE, lang="fr", requested_area=400))
    assert study.synthetic_data and study.footer_simulated and study.ranking_simulated
