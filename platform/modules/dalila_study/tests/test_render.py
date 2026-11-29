import io
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from pypdf import PdfReader

from modules.dalila_study import contract, textline
from modules.dalila_study.contract import LANGUAGES, StudyIncentive, StudyIncentives, render_study
from modules.dalila_study.labels import LABELS, format_km, format_score
from modules.dalila_study.tests import golden
from modules.dalila_study.tests.pdf_text import arabic_share, extract_text, normalise
from modules.dalila_study.tests.sample_study import (
    LOT_ID, LOT_NUMBER, ZONE_CODE, ZONE_NAME_AR, ZONE_NAME_FR, sample_study,
)

PLATFORM = Path(__file__).resolve().parents[3]
SECTIONS = ("section_characteristics", "section_proximity", "section_services", "section_amenities",
            "section_ranking", "section_incentives")


def text_of(study, lang: str) -> str:
    return normalise(extract_text(render_study(study, lang)))


def pages_of(pdf: bytes) -> list[str]:
    return [normalise(page.extract_text() or "") for page in PdfReader(io.BytesIO(pdf)).pages]


def with_ranking(study, **changes):
    return study.model_copy(update={"ranking": study.ranking.model_copy(update=changes)})


@pytest.mark.parametrize("lang", LANGUAGES)
def test_same_study_same_bytes(lang):
    assert render_study(sample_study(), lang) == render_study(sample_study(), lang)


def test_same_bytes_across_processes():
    for seed in ("0", "1"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(
            [sys.executable, "-m", "modules.dalila_study.tests.golden"], cwd=PLATFORM, env=env,
            capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        assert "golden ok" in done.stdout


def test_golden_hashes():
    assert golden.main([]) == 0


@pytest.mark.parametrize("lang", LANGUAGES)
def test_fixed_metadata_no_timestamp(lang):
    pdf = render_study(sample_study(), lang)
    assert b"/CreationDate (D:20260101000000Z" in pdf
    assert b"/ModDate" not in pdf
    today = date.today()
    assert today.strftime("D:%Y%m%d").encode() not in pdf
    assert today.isoformat().encode() not in pdf


@pytest.mark.parametrize("lang", LANGUAGES)
def test_facts_reach_the_pdf(lang):
    study = sample_study()
    text = text_of(study, lang)
    zone = study.zone
    for value in (zone.area_total, zone.area_to_develop, zone.created_year, zone.lot_count, zone.direct_jobs,
                  study.lot.area):
        assert str(value) in text
    assert LOT_NUMBER in text
    for item in study.proximity + study.services:
        if item.known:
            assert format_km(item.km, lang) in text
    assert LABELS["unknown"][lang] in text
    for row in study.ranking.rows:
        assert row.lot_number in text
        assert format_score(row.score) in text
    assert LABELS["subject_rank"][lang].format(rank=2) in text
    out = with_ranking(study, subject_rank=None, subject_in_top=False)
    assert LABELS["out_of_top"][lang].format(n=41) in text_of(out, lang)


@pytest.mark.parametrize("lang", LANGUAGES)
def test_language_of_each_document(lang):
    text = text_of(sample_study(), lang)
    for label in SECTIONS:
        assert LABELS[label][lang] in text
        for other in LANGUAGES:
            if other != lang:
                assert LABELS[label][other] not in text
    if lang == "ar":
        assert arabic_share(text) >= 0.8
    else:
        assert arabic_share(text) == 0
        only_arabic = sample_study().model_copy(update={"zone": sample_study().zone.model_copy(
            update={"name_fr": None})})
        assert arabic_share(text_of(only_arabic, lang)) == 0


def test_mixed_zone_name_exact_in_arabic_document():
    lines = [normalise(line) for line in extract_text(render_study(sample_study(), "ar")).splitlines()]
    expected = normalise(ZONE_NAME_AR)
    # the name row is the label cell followed by the name, on one extracted line
    assert LABELS["field_name"]["ar"] + expected in lines


def test_unrenderable_name_prints_code(monkeypatch):
    monkeypatch.setattr(textline, "draw_value", lambda *args, **kwargs: False)
    for lang in LANGUAGES:
        text = text_of(sample_study(), lang)
        assert LABELS["zone_code"][lang].format(code=ZONE_CODE) in text
        assert LABELS["name_masked"][lang] in text
        assert ZONE_NAME_FR not in text and ZONE_NAME_AR not in text
        assert LOT_NUMBER not in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_masked_names_print_code_and_label(lang):
    study = sample_study()
    study = study.model_copy(update={
        "zone": study.zone.model_copy(update={"name_fr": None, "name_ar": None, "name_masked": True}),
        "lot": study.lot.model_copy(update={"lot_number": None, "number_masked": True})})
    rows = [row.model_copy(update={"zone_name_fr": None, "zone_name_ar": None, "zone_name_masked": True})
            for row in study.ranking.rows]
    study = with_ranking(study, rows=rows)
    text = text_of(study, lang)
    assert LABELS["zone_code"][lang].format(code=ZONE_CODE) in text
    assert LABELS["lot_code"][lang].format(lot_id=LOT_ID) in text
    assert LABELS["name_masked"][lang] in text
    assert "Exemple" not in text and "الخير" not in text


def test_footer_only_for_synthetic():
    footers = {lang: LABELS["footer_simulated"][lang] for lang in LANGUAGES}
    for lang in LANGUAGES:
        pdf = render_study(sample_study(synthetic_data=True), lang)
        pages = pages_of(pdf)
        assert len(pages) >= 2
        assert all(footers[lang] in page for page in pages)
        assert LABELS["ranking_simulated"][lang] in " ".join(pages)

        pages = pages_of(render_study(with_ranking(sample_study(), weights_to_confirm=True), lang))
        assert not any(footers[lang] in page.replace(LABELS["ranking_simulated"][lang], "") for page in pages)
        assert LABELS["ranking_simulated"][lang] in " ".join(pages)

        text = text_of(sample_study(), lang)
        for word in ("simulé", "محاكاة", "simulated"):
            assert word not in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_incentives_empty_sentence(lang):
    assert LABELS["incentives_empty"][lang] in text_of(sample_study(), lang)


@pytest.mark.parametrize("lang", LANGUAGES)
def test_incentive_entry_to_confirm(lang):
    study = sample_study(incentives=StudyIncentives(
        entries=[StudyIncentive(title_fr="Prime Exemple", title_ar="منحة الاستثمار", to_confirm=True)], empty=False))
    text = text_of(study, lang)
    assert LABELS["to_confirm"][lang] in text
    assert LABELS["incentives_empty"][lang] not in text
    assert ("منحة الاستثمار" in text) == (lang == "ar")


@pytest.mark.parametrize("lang", LANGUAGES)
def test_empty_sections_print_none_recorded(lang):
    study = sample_study(proximity=[], services=[], amenities=[])
    study = with_ranking(study, rows=[], subject_rank=None, subject_in_top=False)
    text = text_of(study, lang)
    assert text.count(normalise(LABELS["none_recorded"][lang])) == 4
    assert LABELS["unknown"][lang] not in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_masked_incentive_title_prints_label(lang):
    study = sample_study(incentives=StudyIncentives(
        entries=[StudyIncentive(title_masked=True, to_confirm=True)], empty=False))
    text = text_of(study, lang)
    assert LABELS["name_masked"][lang] in text and LABELS["to_confirm"][lang] in text
    assert LABELS["incentives_empty"][lang] not in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_area_criterion_not_used_sentence(lang):
    without = with_ranking(sample_study(), requested_area=None)
    assert LABELS["area_criterion_unused"][lang] in text_of(without, lang)
    assert LABELS["area_criterion_unused"][lang] not in text_of(sample_study(), lang)


def test_many_pages_never_overflow():
    study = sample_study(services=sample_study().services * 40)
    pdf = render_study(study, "fr")
    assert len(PdfReader(io.BytesIO(pdf)).pages) >= 3
    assert all(f"Page {n}" in page for n, page in enumerate(pages_of(pdf), start=1))


def test_health_ok():
    health = contract.health()
    assert health.module == "dalila_study"
    assert health.status == "ok"
    assert health.details == {"renderer": "fpdf2", "font": "DejaVuSans"}


def test_health_down_without_font(monkeypatch, tmp_path):
    monkeypatch.setattr(textline, "FONT_PATH", tmp_path / "missing.ttf")
    assert contract.health().status == "down"
