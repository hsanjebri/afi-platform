"""Writer for AFI's tracking sheet: the inverse of tracking_xlsx (pure, no I/O besides the returned bytes).

Every layout value (column letters, sheet name, row range, headers, markers) is read from tracking_xlsx
at call time, so a change in the importer's map moves the writer with it. Nothing is logged: cells hold
confidential data, and error messages carry fixed text, a lot id, a field name and counts only.
"""
import math
from dataclasses import dataclass
from datetime import date, datetime, time
from io import BytesIO

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.comments import Comment
from openpyxl.compat.strings import safe_string

from modules.proc_contracts.contract import TenderLot
from modules.proc_importers.adapters import tracking_xlsx

MAX_CELL_CHARS = 32767
MIN_YEAR = 2000
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
LEGEND_SHEET = "Rassed"
AUTHOR = "Rassed"
DATE_FIELDS = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
               "commission_submission", "board_date", "signature_date", "registration_date")
TEXT_FIELDS = ("commission_number", "commission_opinion", "board_number", "board_opinion")


class TrackingExportError(ValueError):
    """The tracking sheet cannot be exported. Messages hold only fixed text, ids, field names, counts."""


class EmptyTable(TrackingExportError):
    def __init__(self):
        super().__init__("Aucun appel d'offres à exporter : le tableau est vide.")


class TooManyLots(TrackingExportError):
    def __init__(self, count: int, capacity: int):
        self.count, self.capacity = count, capacity
        super().__init__(f"Trop de lots pour la feuille de suivi : {count} (capacité {capacity}).")


class CellTooLong(TrackingExportError):
    def __init__(self, lot_id: str | None, field: str):
        self.lot_id, self.field = lot_id, field
        super().__init__(f"Texte trop long pour une cellule Excel (lot {lot_id}, champ {field}).")


class DateOutOfRange(TrackingExportError):
    def __init__(self, lot_id: str | None, field: str):
        self.lot_id, self.field = lot_id, field
        super().__init__(f"Date antérieure à {MIN_YEAR} (lot {lot_id}, champ {field}).")


@dataclass(frozen=True)
class ComputedLabel:
    rule_id: str
    kind: str
    status: str


@dataclass(frozen=True)
class Workbook:
    content: bytes
    rows: int
    cleaned_cells: int


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def reference_cell(reference: str | None, lot: str | None) -> str | None:
    """What goes in column C so that the importer reads back the same reference and lot label."""
    if _blank(reference):
        return None
    if lot is None or tracking_xlsx.lot_of(reference) == lot:
        return reference
    return f"{reference} - القسط {lot}"


class _Writer:
    def __init__(self):
        self.cleaned = 0

    def text(self, cell, value: str, lot_id: str | None = None, field: str = "") -> None:
        s = ILLEGAL_CHARACTERS_RE.sub("", value)
        if s != value:
            self.cleaned += 1
        if len(s) > MAX_CELL_CHARS:
            raise CellTooLong(lot_id, field)
        if s == "":
            return
        cell.value = s
        cell.data_type = "s"
        if s.startswith(FORMULA_PREFIXES):
            cell.quotePrefix = True

    def date(self, cell, v: datetime, lot_id: str, field: str) -> None:
        if v.year < MIN_YEAR:
            raise DateOutOfRange(lot_id, field)
        v = v.replace(second=0, microsecond=0)
        cell.value = v
        cell.number_format = "dd/mm/yyyy" if v.time() == time() else "dd/mm/yyyy hh:mm"

    def amount(self, cell, x: float | None, lot_id: str) -> None:
        if x is None:
            return
        if not math.isfinite(x):
            self.text(cell, str(x), lot_id, "amount_tnd")
        elif float(safe_string(x)) == x:
            cell.value = float(x)
        else:
            self.text(cell, repr(x), lot_id, "amount_tnd")


def _minute(v: datetime | None) -> datetime | None:
    return v.replace(second=0, microsecond=0) if v is not None else None


def _ordered(lots: list[TenderLot]) -> list[list[TenderLot]]:
    groups: dict[int, list[TenderLot]] = {}
    for lot in lots:
        groups.setdefault(lot.n, []).append(lot)

    def first_row(item):
        rows = [lot.row for lot in item[1] if lot.row is not None]
        return (min(rows) if rows else math.inf, item[0])

    ordered = []
    for _, members in sorted(groups.items(), key=first_row):
        ordered.append(sorted(members, key=lambda lot: (lot.lot_index is not None, lot.lot_index or 0)))
    return ordered


def write_tracking(lots: list[TenderLot], as_of: date, label: ComputedLabel) -> Workbook:
    """Write lots in AFI's tracking layout (what tracking_xlsx.main reads) and return the xlsx bytes."""
    ts = tracking_xlsx
    if not lots:
        raise EmptyTable()
    if len(lots) > ts.MAX_LOTS:
        raise TooManyLots(len(lots), ts.MAX_LOTS)

    w = _Writer()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = ts.SHEET
    ws.sheet_view.rightToLeft = True
    cols = ts.COLS
    comment = (f"Valeur calculée par Rassed (règle {label.rule_id}, {label.kind}, {label.status}) "
               ": une valeur, pas une formule.")

    row = ts.FIRST_ROW
    e_filled = False
    for members in _ordered(lots):
        tender = members[0]
        for pos, lot in enumerate(members):
            cell = lambda key, r=row: ws[f"{cols[key]}{r}"]
            first = pos == 0
            ref = reference_cell(lot.reference, lot.lot)
            if ref is not None:
                w.text(cell("reference"), ref, lot.id, "reference")
            if first:
                cell("n").value = lot.n
                if lot.object:
                    w.text(cell("object"), lot.object, lot.id, "object")
                if lot.nature:
                    w.text(cell("nature"), ts.NATURE_RAW.get(lot.nature, lot.nature), lot.id, "nature")
                if lot.contract_days is not None:
                    cell("contract_days").value = lot.contract_days
            elif ref is None:
                w.text(cell("object"), lot.object if not _blank(lot.object) else ts.LOT_ROW,
                       lot.id, "object")
            for key in DATE_FIELDS:
                v = getattr(lot, key)
                if not first and key in ts.SHARED_DATES:
                    t = getattr(tender, key)
                    if v is None:
                        if t is not None:
                            w.text(cell(key), ts.NO_DATE, lot.id, key)
                        continue
                    if _minute(v) == _minute(t):
                        if v.year < MIN_YEAR:
                            raise DateOutOfRange(lot.id, key)
                        continue
                if v is not None:
                    w.date(cell(key), v, lot.id, key)
            for key in TEXT_FIELDS:
                v = getattr(lot, key)
                if v:
                    w.text(cell(key), v, lot.id, key)
            awardee = ts.UNSUCCESSFUL if lot.status == "unsuccessful" else lot.awardee
            if awardee:
                w.text(cell("awardee"), awardee, lot.id, "awardee")
            w.amount(cell("amount"), lot.amount_tnd, lot.id)
            for key in ts.J_KEYS:
                v = getattr(lot, key)
                if v is not None:
                    w.date(ws[f"{ts.J_COLS[key][0]}{row}"], v, lot.id, key)
            if lot.j120 is not None and lot.status not in ("signed", "unsuccessful"):
                text = f"{lot.j120:%d/%m/%Y} / {(lot.j120.date() - as_of).days} j"
                w.text(ws[f"{ts.J_TEXT_COL}{row}"], text, lot.id, "j120")
                e_filled = True
            row += 1

    for key, letter in cols.items():
        w.text(ws[f"{letter}{ts.HEADER_ROW}"], ts.HEADERS[key])
    computed = [(letter, header) for letter, header in ts.J_COLS.values()]
    if e_filled:
        computed.append((ts.J_TEXT_COL, ts.J_COLS["j120"][1]))
    for letter, header in computed:
        c = ws[f"{letter}{ts.HEADER_ROW}"]
        w.text(c, header)
        c.comment = Comment(comment, AUTHOR)
    w.text(ws["A1"], f"Rassed : suivi des appels d'offres au {as_of:%d/%m/%Y} (CONFIDENTIEL)")

    rows = len(lots)
    legend = wb.create_sheet(LEGEND_SHEET)
    lines = [f"Date de référence : {as_of:%d/%m/%Y}",
             f"Nombre de lignes : {rows}",
             "Confidentiel : ne pas transmettre hors de l'AFI"]
    lines += [f"Colonne {letter} ({header.strip()}) : calculée par Rassed, règle {label.rule_id}, "
              f"{label.kind}, {label.status}" for letter, header in computed]
    for i, line in enumerate(lines, start=1):
        w.text(legend[f"A{i}"], line)

    wb.properties.creator = AUTHOR
    wb.properties.lastModifiedBy = None
    out = BytesIO()
    wb.save(out)
    return Workbook(content=out.getvalue(), rows=rows, cleaned_cells=w.cleaned)
