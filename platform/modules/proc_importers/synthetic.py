"""Synthetic, AFI-shaped data set: invented tenders written in the layout the real importers read.

Nothing here comes from AFI's files. Every tender, object, awardee and amount is invented; the layout
constants (sheet names, column letters, row ranges) are written out on purpose, not imported from the
adapters, so a change on one side is caught by the tests instead of being mirrored silently. The clean
JSON is produced by the real importer, never written by hand.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import openpyxl

from kernel.config import resolve
from modules.proc_importers import service

SYNTHETIC_AS_OF = date(2026, 11, 27)

BANNER = "DONNÉES SYNTHÉTIQUES : aucune donnée AFI"
WORKBOOK_TITLE = "Synthetic AFI-shaped data"
MARKER_SHEET = "SYNTHETIC"

TRACKING_FILE = "suivi_ao_2026.xlsx"
TRACKING_SHEET = "آجال الصفقات"
TRACKING_FIRST_ROW = 8
TRACKING_LABEL_ROW = 7
PLAN_FILE = "plan_previsionnel_2026.xlsx"
PLAN_TENDER_SHEET = "طلبات العروض"
PLAN_CONSULT_SHEET = "الإستشارات"
PLAN_TENDER_FIRST_ROW = 9
PLAN_TENDER_LABEL_ROW = 8
PLAN_STEPS = 9

COLUMNS = {
    "n": "B", "reference": "C", "object": "D", "nature": "F", "contract_days": "G",
    "plan_month": "L", "tuneps_insertion": "N", "opening": "O",
    "sent_for_evaluation": "Q", "evaluation_report": "S",
    "commission_submission": "AB", "commission_opinion": "AC",
    "awardee": "AD", "board_date": "AF", "signature_date": "AH", "amount": "AJ",
}
# AFI-style J columns, in the real sheet's layout (letters and header texts), none read by the importer.
# Dates are written on tender rows only; column E holds invented text under the same long J120 header.
J120_HEADER = "J120 Date limite de validit\u00e9 de l\u2019offre "
J_TEXT_COLUMN = "E"
J_COLUMNS = {"W": ("J60", 61), "X": ("J90", 91), "Y": (J120_HEADER, 121), "Z": ("J120 (-45j)", 76)}

MONTH_NAMES = ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان",
               "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

PLACEHOLDER = "placeholder"  # the 1900-01-01 date AFI uses for "not yet"
TEXT_DATE = "text_date"      # a date written as DD/MM/YYYY text
OPINION = "avis fictif"
UNSUCCESSFUL = "غير مثمر"
NATURE = "عادية"
CONTRACT_DAYS = 90


@dataclass(frozen=True)
class SyntheticLot:
    """One lot row; offsets are days from as_of. Opening and sent are given on a tender's first row only."""
    n: int
    lot: int | None = None
    opening: int | None = None
    sent: int | str | None = None
    report: int | None = None
    submission: int | None = None
    opinion: bool = False
    board: int | None = None
    signature: int | None = None
    awardee: str | None = None
    amount: int | float | str | None = None


PORTFOLIO = [
    SyntheticLot(101),
    SyntheticLot(102, opening=10),
    SyntheticLot(103, opening=-20, sent=PLACEHOLDER),
    SyntheticLot(104, 1, opening=-60, sent=-50),
    SyntheticLot(104, 2),
    SyntheticLot(104, 3, report=-5),
    SyntheticLot(105, opening=-91, sent=-85, report=-70, submission=-40, opinion=True),
    SyntheticLot(106, opening=-116, sent=-110, report=-90, submission=-60, opinion=True, board=-3),
    SyntheticLot(107, opening=-121, sent=-115, report=-95),
    SyntheticLot(108, opening=-124, sent=-118),
    SyntheticLot(109, opening=-126, sent=-120, report=-100, submission=-70, opinion=True),
    SyntheticLot(110, opening=-127, sent=-120, report=-100, submission=-60, opinion=True, board=-10),
    SyntheticLot(111, 1, opening=-160, sent=-150),
    SyntheticLot(111, 2, report=-100),
    SyntheticLot(112, opening=-200, sent=-190, report=-170, submission=-150, opinion=True, board=-130,
                 signature=-110, awardee="Entreprise fictive A", amount=120000),
    SyntheticLot(113, opening=-150, sent=-140, report=-120, submission=-100, awardee=UNSUCCESSFUL, amount=UNSUCCESSFUL),
    SyntheticLot(114, opening=-70, sent=-60, report=-40, submission=-21),
    SyntheticLot(115, opening=-230, sent=-220, report=-205, submission=-185, opinion=True, board=-160,
                 signature=-150, awardee="Entreprise fictive B", amount="85 500,5"),
    # planted anomaly: the report is dated before the file was sent for evaluation
    SyntheticLot(116, opening=-180, sent=-170, report=-175, submission=-150, opinion=True, board=-130,
                 signature=-120, awardee="Entreprise fictive C", amount=40000),
    SyntheticLot(117, opening=-80, sent=-75, report=-60, submission=-40, opinion=True, board=-2),
    SyntheticLot(118, opening=-95, sent=-90, report=-60),
]


def _at(as_of: date, offset: int, hour: int = 0) -> datetime:
    return datetime.combine(as_of + timedelta(days=offset), time(hour))


def _marker_sheet(wb: openpyxl.Workbook) -> None:
    wb.create_sheet(MARKER_SHEET)["A1"] = BANNER


def _properties(wb: openpyxl.Workbook) -> None:
    wb.properties.title = WORKBOOK_TITLE
    wb.properties.creator = "synthetic"
    wb.properties.created = datetime(2026, 1, 1)
    wb.properties.modified = datetime(2026, 1, 1)


def _write_tracking(path: Path, as_of: date) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = TRACKING_SHEET
    ws["A1"] = BANNER
    for key, letter in COLUMNS.items():
        ws[f"{letter}{TRACKING_LABEL_ROW}"] = key
    ws[f"{J_TEXT_COLUMN}{TRACKING_LABEL_ROW}"] = J120_HEADER
    for letter, (header, _) in J_COLUMNS.items():
        ws[f"{letter}{TRACKING_LABEL_ROW}"] = header

    opening = None
    for i, lot in enumerate(PORTFOLIO, start=TRACKING_FIRST_ROW):
        first = lot.lot in (None, 1)
        c = lambda key: ws[f"{COLUMNS[key]}{i}"]
        number = f"{lot.n - 100:02d}"
        if first:
            opening = _at(as_of, lot.opening, 10) if lot.opening is not None else None
            c("n").value = lot.n
            c("object").value = f"Objet fictif {lot.n}"
            c("nature").value = NATURE
            c("contract_days").value = CONTRACT_DAYS
            if opening is not None:
                c("plan_month").value = (opening - timedelta(days=45)).replace(day=1, hour=0)
                if lot.n == 102:
                    c("tuneps_insertion").value = (as_of - timedelta(days=10)).strftime("%d/%m/%Y")
                else:
                    c("tuneps_insertion").value = _at(as_of, lot.opening - 20)
                c("opening").value = opening
            if lot.sent == PLACEHOLDER:
                c("sent_for_evaluation").value = datetime(1900, 1, 1)
            elif lot.sent is not None:
                c("sent_for_evaluation").value = _at(as_of, lot.sent)
        c("reference").value = f"AO-S {number}/2026" + (f" - القسط {lot.lot}" if lot.lot else "")
        for key, offset in (("evaluation_report", lot.report), ("commission_submission", lot.submission),
                            ("board_date", lot.board), ("signature_date", lot.signature)):
            if offset is not None:
                c(key).value = _at(as_of, offset)
        if lot.opinion:
            c("commission_opinion").value = OPINION
        if lot.awardee is not None:
            c("awardee").value = lot.awardee
        if lot.amount is not None:
            c("amount").value = lot.amount
        if first and opening is not None:  # lot rows leave the J cells blank, as AFI does
            for letter, (_, days) in J_COLUMNS.items():
                ws[f"{letter}{i}"] = opening + timedelta(days=days)
            j120 = opening + timedelta(days=121)
            ws[f"{J_TEXT_COLUMN}{i}"] = f"{j120:%d/%m/%Y} / {(j120.date() - as_of).days} j"

    _marker_sheet(wb)
    _properties(wb)
    wb.save(path)


def _step_cell(n: int, step: int) -> str:
    return f"{MONTH_NAMES[(n + step) % 12]} 2026"


def _write_plan(path: Path) -> None:
    wb = openpyxl.Workbook()
    tenders = wb.active
    tenders.title = PLAN_TENDER_SHEET
    tenders["A1"] = BANNER
    for col, label in enumerate(["n", "object", "cost", "duration", "method", "procedure", "funding"], 1):
        tenders.cell(PLAN_TENDER_LABEL_ROW, col, label)
    for n in range(1, 9):
        r = PLAN_TENDER_FIRST_ROW + n - 1
        values = [n, f"Objet fictif plan {n}", 100 * n, 30 * n, "méthode fictive", "procédure fictive",
                  "budget fictif"]
        for col, v in enumerate(values, 1):
            tenders.cell(r, col, v)
        for step in range(PLAN_STEPS):
            if not (n == 1 and step == 3):  # one empty step cell
                tenders.cell(r, 8 + step, _step_cell(n, step))
    tenders.cell(PLAN_TENDER_FIRST_ROW + 8, 1, "المجموع")  # total row, must be ignored

    consult = wb.create_sheet(PLAN_CONSULT_SHEET)
    consult["A1"] = BANNER
    for n in range(1, 4):
        r = 1 + n
        for col, v in enumerate([n, f"Objet fictif plan {8 + n}", 20 * n, 15 * n, "budget fictif"], 1):
            consult.cell(r, col, v)
        for step in range(PLAN_STEPS):
            if not (n == 1 and step == 2):
                consult.cell(r, 6 + step, _step_cell(n + 3, step))

    _marker_sheet(wb)
    _properties(wb)
    wb.save(path)


def write_workbooks(raw_dir: Path, as_of: date) -> None:
    """Write the two synthetic workbooks in AFI's layout into raw_dir (must exist)."""
    _write_tracking(raw_dir / TRACKING_FILE, as_of)
    _write_plan(raw_dir / PLAN_FILE)


def _holds_files(folder: Path) -> bool:
    return folder.exists() and any(p.is_file() for p in folder.rglob("*"))


def write_dataset(data_dir: Path, as_of: date = SYNTHETIC_AS_OF) -> tuple[int, int]:
    """Write workbooks, SYNTHETIC.md and the clean JSON under data_dir; return (lots, plan items).

    Refuses the repository's own data/rassed folder and any folder whose raw/ or clean/ holds a file.
    """
    data_dir = Path(data_dir)
    if data_dir.resolve() == resolve(Path("data/rassed")).resolve():
        raise ValueError("refusing to write synthetic data into the repository's data/rassed folder")
    raw, clean = data_dir / "raw", data_dir / "clean"
    if _holds_files(raw) or _holds_files(clean):
        raise ValueError("refusing to write synthetic data into a folder that already holds files")
    raw.mkdir(parents=True, exist_ok=True)
    clean.mkdir(parents=True, exist_ok=True)
    write_workbooks(raw, as_of)
    (data_dir / "SYNTHETIC.md").write_text(
        "# Données synthétiques\n\n"
        "Ce dossier est généré par du code (`proc_importers.synthetic`) : toutes les valeurs sont inventées.\n"
        "Il ne contient aucune donnée AFI.\n",
        encoding="utf-8")
    service.regenerate_clean(raw, clean, today=datetime.combine(as_of, time.min))
    lots, items = service.read_clean(clean)
    return len(lots), len(items)
