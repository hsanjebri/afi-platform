"""The PDF of a composed study: A4, 20 mm margins, every string drawn through `textline`.

Headings, field names and sentences come from `labels.py`; the only data-borne text is zone names, lot numbers and incentive titles,
drawn with `draw_value` (a value that cannot be drawn is replaced by its code and the "name withheld" label).
Facts are label/value rows, mirrored for Arabic. The output carries fixed metadata and no date in the content.
"""
import unicodedata
from datetime import datetime, timezone
from collections.abc import Callable
from decimal import Decimal

from fpdf import FPDF

from kernel.health import ModuleHealth
from modules.dalila_study import textline
from modules.dalila_study.contract import Study, StudyDistance, StudyLanguage, StudyRankRow
from modules.dalila_study.labels import (
    CATEGORY_LABELS, KIND_LABELS, LABELS, format_int, format_km, format_score,
)

MARGIN = 20.0
PAGE_HEIGHT = 297.0
CONTENT_WIDTH = 170.0
BOTTOM = PAGE_HEIGHT - MARGIN - 6.0  # the footer sits in the last 6 mm
FOOTER_Y = PAGE_HEIGHT - MARGIN
LINE = 6.0
BODY_SIZE = 10.0
HEADING_SIZE = 12.0
TITLE_SIZE = 18.0
LABEL_WIDTH = 85.0
VALUE_WIDTH = 80.0
GAP = 5.0
COLUMNS = (("field_rank", 18.0), ("field_zone", 58.0), ("field_lot_number", 30.0), ("field_lot_area", 30.0),
           ("field_score", 34.0))
CREATED = datetime(2026, 1, 1, tzinfo=timezone.utc)
AUTHOR = "AFI — Dalila"


def _has_arabic(text: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in text if unicodedata.category(ch).startswith("L"))


class _Page:
    def __init__(self, study: Study, lang: StudyLanguage) -> None:
        self.study = study
        self.lang = lang
        self.rtl = lang == "ar"
        self.base: textline.Base = "rtl" if self.rtl else "ltr"
        self.align: textline.Align = "right" if self.rtl else "left"
        self.pdf: FPDF = textline.new_document(rtl=self.rtl)
        self.pdf.set_lang(lang)
        self.pdf.set_title(self.t("title"))
        self.pdf.set_author(AUTHOR)
        self.pdf.set_creator(AUTHOR)
        self.pdf.set_producer(AUTHOR)
        self.pdf.set_creation_date(CREATED)
        self.y = MARGIN

    def t(self, label: str, **fields: object) -> str:
        return LABELS[label][self.lang].format(**fields)

    # ---- flow --------------------------------------------------------------------------------------------------

    def footer(self) -> None:
        pdf = self.pdf
        pdf.set_font_size(8.0)
        page = self.t("page", n=pdf.page_no())
        textline.draw_text(pdf, page, x=MARGIN, y=FOOTER_Y, width=CONTENT_WIDTH, line_height=4.0, base=self.base,
                           align=self.align)
        if self.study.footer_simulated:
            textline.draw_text(pdf, self.t("footer_simulated"), x=MARGIN, y=FOOTER_Y, width=CONTENT_WIDTH,
                               line_height=4.0, base=self.base, align="left" if self.rtl else "right")
        pdf.set_font_size(BODY_SIZE)

    def need(self, height: float) -> None:
        if self.y + height <= BOTTOM:
            return
        self.footer()
        self.pdf.add_page()
        self.pdf.set_font_size(BODY_SIZE)
        self.y = MARGIN

    def text(self, text: str, *, x: float = MARGIN, width: float = CONTENT_WIDTH, size: float = BODY_SIZE) -> float:
        self.pdf.set_font_size(size)
        lines = textline.wrap(self.pdf, text, width, self.base)
        self.need(max(1, len(lines)) * LINE)
        end = textline.draw_text(self.pdf, text, x=x, y=self.y, width=width, line_height=LINE, base=self.base,
                                 align=self.align)
        self.pdf.set_font_size(BODY_SIZE)
        return end

    def paragraph(self, text: str, *, size: float = BODY_SIZE) -> None:
        self.y = self.text(text, size=size)

    def heading(self, label: str) -> None:
        self.y += 3.0
        self.need(2 * LINE)
        self.paragraph(self.t(label), size=HEADING_SIZE)
        self.y += 1.0

    # ---- data-borne values -------------------------------------------------------------------------------------

    def value(self, text: str, *, x: float, width: float) -> float | None:
        """Draw a zone name or lot number; the new y, or None when it could not be drawn."""
        self.pdf.set_font_size(BODY_SIZE)
        self.need(2 * LINE)
        if textline.draw_value(self.pdf, text, x=x, y=self.y, width=width, line_height=LINE, base=self.base,
                               align=self.align):
            return self.pdf.get_y()
        return None

    def zone_text(self, name_fr: str | None, name_ar: str | None, masked: bool) -> str | None:
        """The name to print in this language, or None when the code stands in."""
        if masked:
            return None
        if self.lang == "ar":
            return name_ar or name_fr or None
        if name_fr and not _has_arabic(name_fr):
            return name_fr
        return None

    def zone_cell(
        self, code: int | None, name_fr: str | None, name_ar: str | None, masked: bool, *, x: float, width: float,
    ) -> float:
        name = self.zone_text(name_fr, name_ar, masked)
        if name is not None:
            end = self.value(name, x=x, width=width)
            if end is not None:
                return end
            masked = True
        code_text = self.t("zone_code", code=code) if code is not None else self.t("unknown")
        if masked:
            code_text = f"{code_text} ({self.t('name_masked')})"
        return self.text(code_text, x=x, width=width)

    def number_cell(self, lot_id: int, number: str | None, masked: bool, *, x: float, width: float) -> float:
        if number is not None and not masked:
            end = self.value(number, x=x, width=width)
            if end is not None:
                return end
            masked = True
        text = self.t("lot_code", lot_id=lot_id)
        if masked:
            text = f"{text} ({self.t('name_masked')})"
        return self.text(text, x=x, width=width)

    # ---- rows --------------------------------------------------------------------------------------------------

    def _columns(self) -> tuple[float, float]:
        """The x of the label cell and of the value cell."""
        if self.rtl:
            return MARGIN + CONTENT_WIDTH - LABEL_WIDTH, MARGIN
        return MARGIN, MARGIN + CONTENT_WIDTH - VALUE_WIDTH

    def row(self, label: str, value: str) -> None:
        label_x, value_x = self._columns()
        self.need(2 * LINE)
        top = self.y
        end_label = self.text(label, x=label_x, width=LABEL_WIDTH - GAP)
        self.y = top
        end_value = self.text(value, x=value_x, width=VALUE_WIDTH)
        self.y = max(end_label, end_value) + 1.0

    def row_with(self, label: str, draw: Callable[[float, float], float]) -> None:
        label_x, value_x = self._columns()
        self.need(2 * LINE)
        top = self.y
        end_label = self.text(label, x=label_x, width=LABEL_WIDTH - GAP)
        self.y = top
        end_value = draw(value_x, VALUE_WIDTH)
        self.y = max(end_label, end_value) + 1.0

    def distance_text(self, item: StudyDistance) -> str:
        if not item.known or item.km is None:
            return self.t("unknown")
        text = f"{format_km(item.km, self.lang)} {self.t('unit_km')}"
        if item.basis == "straight_line":
            text = f"{text} ({self.t('straight_line')})"
        return text

    def optional(self, value: int | None) -> str:
        return self.t("unknown") if value is None else format_int(value)

    # ---- sections ----------------------------------------------------------------------------------------------

    def title(self) -> None:
        study = self.study
        self.paragraph(self.t("title"), size=TITLE_SIZE)
        self.y += 2.0
        if study.subject == "lot" and study.lot is not None:
            self.paragraph(self.t("lot_code", lot_id=study.lot.lot_id))
        else:
            self.paragraph(f"{self.t('subject_zone')} — {self.t('zone_code', code=study.zone.code)}")

    def characteristics(self) -> None:
        study, zone = self.study, self.study.zone
        self.heading("section_characteristics")
        if study.subject == "lot" and study.lot is not None:
            lot = study.lot
            self.row_with(
                self.t("field_lot_number"),
                lambda x, w: self.number_cell(lot.lot_id, lot.lot_number, lot.number_masked, x=x, width=w))
            self.row(self.t("field_lot_area"), self.optional(lot.area))
        self.row_with(
            self.t("field_name"),
            lambda x, w: self.zone_cell(zone.code, zone.name_fr, zone.name_ar, zone.name_masked, x=x, width=w))
        self.row(self.t("field_area_total"), self.optional(zone.area_total))
        self.row(self.t("field_area_to_develop"), self.optional(zone.area_to_develop))
        self.row(self.t("field_created_year"), self.optional(zone.created_year))
        self.row(self.t("field_sanitized"), self.t("yes" if zone.sanitized else "no"))
        if zone.sanitation_year is not None:
            self.row(self.t("field_sanitation_year"), format_int(zone.sanitation_year))
        self.row(self.t("field_lot_count"), format_int(zone.lot_count))
        self.row(self.t("field_direct_jobs"), self.optional(zone.direct_jobs))

    def proximity(self) -> None:
        self.heading("section_proximity")
        if not self.study.proximity:
            self.paragraph(self.t("none_recorded"))
        for item in self.study.proximity:
            label = KIND_LABELS.get(item.key, {}).get(self.lang) or LABELS["unknown"][self.lang]
            self.row(label, self.distance_text(item))

    def services(self) -> None:
        self.heading("section_services")
        if not self.study.services:
            self.paragraph(self.t("none_recorded"))
        order = list(CATEGORY_LABELS)
        position = {key: i for i, key in enumerate(order)}
        ordered = sorted(
            self.study.services,
            key=lambda s: (position.get(s.key, len(order) - 1), s.km if s.km is not None else Decimal("1e9")))
        for item in ordered:
            labels = CATEGORY_LABELS.get(item.key) or CATEGORY_LABELS["other"]
            self.row(labels[self.lang], self.distance_text(item))

    def amenities(self) -> None:
        self.heading("section_amenities")
        known = [kind for kind in KIND_LABELS if kind in set(self.study.amenities)]
        if not known:
            self.paragraph(self.t("none_recorded"))
        for kind in known:
            self.paragraph(KIND_LABELS[kind][self.lang])

    def _cell_xs(self) -> list[tuple[float, float]]:
        xs = []
        cursor = MARGIN + CONTENT_WIDTH if self.rtl else MARGIN
        for _, width in COLUMNS:
            if self.rtl:
                cursor -= width
                xs.append((cursor, width))
            else:
                xs.append((cursor, width))
                cursor += width
        return xs

    def _rank_row(self, row: StudyRankRow) -> None:
        xs = self._cell_xs()
        self.need(2 * LINE)
        top = self.y
        ends = []

        def at(index: int) -> tuple[float, float]:
            x, width = xs[index]
            self.y = top
            return x, width - GAP

        x, w = at(0)
        ends.append(self.text(format_int(row.rank), x=x, width=w))
        x, w = at(1)
        ends.append(self.zone_cell(row.zone_code, row.zone_name_fr, row.zone_name_ar, row.zone_name_masked,
                                   x=x, width=w))
        x, w = at(2)
        ends.append(self.number_cell(row.lot_id, row.lot_number, row.number_masked, x=x, width=w))
        x, w = at(3)
        ends.append(self.text(self.optional(row.area), x=x, width=w))
        x, w = at(4)
        ends.append(self.text(f"{format_score(row.score)} / {format_score(row.max_score)}", x=x, width=w))
        self.y = max(ends) + 1.0

    def ranking(self) -> None:
        study, ranking = self.study, self.study.ranking
        self.heading("section_ranking")
        if study.ranking_simulated:
            self.paragraph(self.t("ranking_simulated"))
        if ranking.requested_area is None:
            self.paragraph(self.t("area_criterion_unused"))
        if not ranking.rows:
            self.paragraph(self.t("none_recorded"))
        else:
            xs = self._cell_xs()
            self.need(2 * LINE)
            top = self.y
            ends = []
            for (label, _), (x, width) in zip(COLUMNS, xs):
                self.y = top
                ends.append(self.text(self.t(label), x=x, width=width - GAP))
            self.y = max(ends) + 1.0
            for row in ranking.rows:
                self._rank_row(row)
        if study.subject == "lot":
            if ranking.subject_rank is not None:
                self.paragraph(self.t("subject_rank", rank=ranking.subject_rank))
            else:
                self.paragraph(self.t("out_of_top", n=ranking.candidates))

    def incentives(self) -> None:
        incentives = self.study.incentives
        self.heading("section_incentives")
        if incentives.empty or not incentives.entries:
            self.paragraph(self.t("incentives_empty"))
            return
        for entry in incentives.entries:
            if entry.title_masked:
                self.paragraph(self.t("name_masked"))
                if entry.to_confirm:
                    self.paragraph(self.t("to_confirm"))
                continue
            title = entry.title_ar or entry.title_fr if self.rtl else entry.title_fr
            if title is not None and self.lang != "ar" and _has_arabic(title):
                title = None
            if title is not None:
                end = self.value(title, x=MARGIN, width=CONTENT_WIDTH)
                if end is not None:
                    self.y = end
            if entry.to_confirm:
                self.paragraph(self.t("to_confirm"))

    def closing(self) -> None:
        self.y += 4.0
        self.paragraph(self.t("closing"))

    def build(self) -> bytes:
        self.title()
        self.characteristics()
        self.proximity()
        self.services()
        self.amenities()
        self.ranking()
        self.incentives()
        self.closing()
        self.footer()
        return bytes(self.pdf.output())


def render_study(study: Study, lang: StudyLanguage) -> bytes:
    """Render the study as a PDF in `lang`; the same study gives the same bytes."""
    return _Page(study, lang).build()


def health() -> ModuleHealth:
    present = textline.FONT_PATH.is_file()
    return ModuleHealth(
        module="dalila_study", status="ok" if present else "down",
        details={"renderer": "fpdf2", "font": "DejaVuSans"})
