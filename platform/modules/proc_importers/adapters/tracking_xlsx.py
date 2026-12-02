"""Importer prototype for AFI's 2026 tender tracking sheet (جدول متابعة ... 2026).

Reads the raw .xlsx, cleans every row (one row per tender lot), and writes
clean/tenders_2026.json and clean/tenders_2026.csv.

Excel adapter used by proc_importers.service.regenerate_clean (copied from data/rassed/scripts/import_tracking.py).
"""
import csv
import json
import re
from datetime import date, datetime
from pathlib import Path

import openpyxl

from modules.proc_rules.contract import internal_rule_days, j120_milestones

DG_RULE = "dg_authorization_if_late_evaluation"

SHEET = "آجال الصفقات"
FIRST_ROW, LAST_ROW = 8, 58  # tender rows; summary block starts below

# Column letters as they are in AFI's sheet (header row 7)
COLS = {
    "n": "B", "reference": "C", "object": "D", "nature": "F", "contract_days": "G",
    "plan_month": "L", "tuneps_insertion": "N", "opening": "O",
    "sent_for_evaluation": "Q", "evaluation_report": "S",
    "commission_number": "AA", "commission_submission": "AB", "commission_opinion": "AC",
    "awardee": "AD", "board_number": "AE", "board_date": "AF", "board_opinion": "AG",
    "signature_date": "AH", "registration_date": "AI", "amount": "AJ",
}

HEADER_ROW = 7
J_COLS: dict[str, tuple[str, str]] = {
    "j60": ("W", "J60"),
    "j90": ("X", "J90"),
    "j120": ("Y", "J120 Date limite de validit\u00e9 de l\u2019offre "),
    "j120_minus_45": ("Z", "J120 (-45j)"),
}
J_TEXT_COL = "E"
# Rassed's labels (owner ruling); AFI's exact header texts replace this constant when supplied
HEADERS: dict[str, str] = {
    "n": "N\u00b0 / \u0639\u062f\u062f",
    "reference": "R\u00e9f\u00e9rence / \u0627\u0644\u0645\u0631\u062c\u0639",
    "object": "Objet / \u0627\u0644\u0645\u0648\u0636\u0648\u0639",
    "nature": "Nature / \u0627\u0644\u0637\u0628\u064a\u0639\u0629",
    "contract_days": "D\u00e9lai du contrat (jours) / \u0623\u062c\u0644 \u0627\u0644\u0639\u0642\u062f (\u0623\u064a\u0627\u0645)",
    "plan_month": "Mois pr\u00e9vu / \u0627\u0644\u0634\u0647\u0631 \u0627\u0644\u0645\u0642\u0631\u0631",
    "tuneps_insertion": "Insertion TUNEPS / \u0627\u0644\u0646\u0634\u0631 \u0628\u0627\u0644\u0646\u0638\u0627\u0645",
    "opening": "Ouverture des offres / \u0641\u062a\u062d \u0627\u0644\u0639\u0631\u0648\u0636",
    "sent_for_evaluation": "Envoi pour \u00e9valuation / \u0627\u0644\u0625\u062d\u0627\u0644\u0629 \u0644\u0644\u062a\u0642\u064a\u064a\u0645",
    "evaluation_report": "Rapport d'\u00e9valuation / \u062a\u0642\u0631\u064a\u0631 \u0627\u0644\u062a\u0642\u064a\u064a\u0645",
    "commission_number": "N\u00b0 commission / \u0639\u062f\u062f \u0627\u0644\u0644\u062c\u0646\u0629",
    "commission_submission": "Soumission \u00e0 la commission / \u0627\u0644\u0639\u0631\u0636 \u0639\u0644\u0649 \u0627\u0644\u0644\u062c\u0646\u0629",
    "commission_opinion": "Avis de la commission / \u0631\u0623\u064a \u0627\u0644\u0644\u062c\u0646\u0629",
    "awardee": "Attributaire / \u0627\u0644\u0645\u062a\u0639\u0627\u0642\u062f",
    "board_number": "N\u00b0 conseil / \u0639\u062f\u062f \u0627\u0644\u0645\u062c\u0644\u0633",
    "board_date": "Date du conseil / \u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0645\u062c\u0644\u0633",
    "board_opinion": "Avis du conseil / \u0631\u0623\u064a \u0627\u0644\u0645\u062c\u0644\u0633",
    "signature_date": "Date de signature / \u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0625\u0645\u0636\u0627\u0621",
    "registration_date": "Date d'enregistrement / \u062a\u0627\u0631\u064a\u062e \u0627\u0644\u062a\u0633\u062c\u064a\u0644",
    "amount": "Montant (TND) / \u0627\u0644\u0645\u0628\u0644\u063a (\u062f.\u062a)",
}
NO_DATE = "sans date / \u062f\u0648\u0646 \u062a\u0627\u0631\u064a\u062e"
LOT_ROW = "lot / \u0642\u0633\u0637"
MAX_LOTS = LAST_ROW - FIRST_ROW + 1

NATURE = {"عادية": "ordinary", "وفق الإجراءات المبسطة": "simplified", "إطارية": "framework"}
NATURE_RAW = {v: k for k, v in NATURE.items()}
UNSUCCESSFUL = "غير مثمر"
J_KEYS = ("j60", "j90", "j120", "j120_minus_45")
SHARED_DATES = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation")


def is_no_date(v) -> bool:
    """True only for the exact NO_DATE marker (whitespace runs collapsed): it stops a lot row
    from inheriting its tender row's shared date."""
    return isinstance(v, str) and " ".join(v.split()) == NO_DATE


def parse_date(v):
    """AFI cells hold real datetimes, 'DD/MM/YYYY HH:MM' strings, or 1900 placeholders."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return None if v.year < 2000 else v
    s = re.sub(r"\s+", " ", str(v)).strip()
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            d = datetime.strptime(s, fmt)
            return None if d.year < 2000 else d
        except ValueError:
            pass
    return None


def parse_amount(v):
    if v is None:
        return None
    s = str(v).strip()
    if UNSUCCESSFUL in s or not s:
        return None
    try:
        return float(s.replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def iso(d):
    return d.strftime("%Y-%m-%d %H:%M") if d else None


def lot_of(ref):
    if not ref:
        return None
    m = re.search(r"القسط\s*(\S+)", ref)
    return m.group(1) if m else None


def base_ref(ref):
    if not ref:
        return None
    m = re.search(r"\d{2}/\d{4}", ref)
    return m.group(0) if m else ref.strip()


def kind_of(obj):
    o = obj or ""
    if "مهمة إدارة" in o:
        return "supervision"
    if o.startswith("دراسة") or "دراسة" in o[:12]:
        return "study"
    if "أشغال" in o or "إنجاز" in o:
        return "works"
    return "supplies_services"


def status_of(r):
    if r["awardee"] == UNSUCCESSFUL:
        return "unsuccessful"
    if r["signature_date"]:
        return "signed"
    if r["board_date"]:
        return "approved_waiting_signature"
    if r["commission_submission"]:
        return "at_commission"
    if r["evaluation_report"]:
        return "evaluated"
    if r["sent_for_evaluation"]:
        return "under_evaluation"
    if r["opening"]:
        return "opened" if r["opening"] <= r["_today"] else "published"
    return "not_launched"


class AfiComparisonError(ValueError):
    """The comparison with AFI's J-columns cannot be done. Messages hold only fixed text,
    keys, column letters, row numbers and counts, never cell contents."""


def _parse_rows(ws):
    """Parse the tender rows of the sheet (lot rows inherit SHARED_DATES from their tender)."""
    rows, current = [], {}
    for i in range(FIRST_ROW, LAST_ROW + 1):
        cell = lambda key: ws[f"{COLS[key]}{i}"].value
        if not any(cell(k) not in (None, "") for k in ("n", "reference", "object")):
            continue
        if cell("n") is not None:  # a new tender starts; lot rows below inherit its fields
            current = {"n": cell("n"), "object": (cell("object") or "").strip(),
                       "nature_raw": cell("nature"), "contract_days": cell("contract_days")}
        ref = cell("reference")
        r = {
            "row": i,
            "n": current.get("n"),
            "reference": base_ref(ref),
            "lot": lot_of(ref),
            "object": current.get("object"),
            "kind": kind_of(current.get("object")),
            "nature": NATURE.get((current.get("nature_raw") or "").strip(), current.get("nature_raw")),
            "contract_days": current.get("contract_days"),
        }
        for k in ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation",
                  "evaluation_report", "commission_submission", "board_date",
                  "signature_date", "registration_date"):
            r[k] = parse_date(cell(k))
            # lot rows often leave the shared tender dates blank: inherit them
            if r[k] is None and cell("n") is None and k in SHARED_DATES and not is_no_date(cell(k)):
                r[k] = current.get(k)
            if cell("n") is not None:
                current[k] = r[k]
        for k in ("commission_number", "commission_opinion", "board_number", "board_opinion"):
            v = cell(k)
            r[k] = str(v).strip() if v not in (None, "") else None
        aw = cell("awardee")
        r["awardee"] = aw.strip() if isinstance(aw, str) and aw.strip() else None
        r["amount_tnd"] = parse_amount(cell("amount"))
        rows.append(r)
    return rows


def main(raw_dir, out_dir, today=None):
    today = today or datetime.now()
    ws = openpyxl.load_workbook(Path(raw_dir) / "suivi_ao_2026.xlsx", data_only=True)[SHEET]
    rows = []
    # the Director General threshold is an internal rule: it has a value only once a person validated it (#62)
    dg_limit = internal_rule_days(DG_RULE)
    for r in _parse_rows(ws):
        # J-dates come from the offer_validity_j120 rule (opening + 121 days for J120, AFI's own
        # formula); the opening's time of day is kept.
        # The evaluation target and the DG authorization flag come from internal rules read through proc_rules.
        op = r["opening"]
        if op:
            ms = j120_milestones(op).value
            for k in J_KEYS:
                r[k] = datetime.combine(ms[k], op.time())
        else:
            for k in J_KEYS:
                r[k] = None
        se, er = r["sent_for_evaluation"], r["evaluation_report"]
        r["evaluation_days"] = ((er or today) - se).days if se else None
        r["dg_authorization_needed"] = (
            r["evaluation_days"] > dg_limit if r["evaluation_days"] is not None and dg_limit is not None else None)
        r["_today"] = today
        r["status"] = status_of(r)
        del r["_today"]
        if r["j120"] and r["status"] not in ("signed", "unsuccessful"):
            r["days_left_to_j120"] = (r["j120"] - today).days
        else:
            r["days_left_to_j120"] = None
        r["board_after_j120"] = bool(r["board_date"] and r["j120"] and r["board_date"] > r["j120"])
        rows.append(r)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ser = [{k: iso(v) if isinstance(v, datetime) else v for k, v in r.items()} for r in rows]
    (out / "tenders_2026.json").write_text(json.dumps(ser, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(out / "tenders_2026.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(ser[0].keys()))
        w.writeheader()
        w.writerows(ser)
    return rows


def _normalise_header(v):
    s = re.sub(r"\s+", " ", v).strip().upper()
    for dash in ("\u2212", "\u2013", "\u2014"):
        s = s.replace(dash, "-")
    return re.sub(r" ?- ?", "-", s)


# Header grammar, on the normalised text. The checkpoint is tried before J120, and J120 only accepts a
# description that starts with a letter, so "J120-45" or "J120 (-45j)" is never read as J120.
# AFI's real headers: "J60", "J90", "J120 Date limite de validité de l’offre", "J120 (-45j)".
_J_PATTERNS = (
    ("j60", re.compile(r"J ?60")),
    ("j90", re.compile(r"J ?90")),
    ("j120_minus_45", re.compile(r"J ?120-45(?: ?J)?|J ?120 ?\(-45(?: ?J)?\)")),
    ("j120", re.compile(r"J ?120(?: [^\d(\-].*)?")),
)


def header_key(text: str) -> str | None:
    """j60 / j90 / j120 / j120_minus_45 for a J-column header, else None."""
    s = _normalise_header(text)
    return next((key for key, pattern in _J_PATTERNS if pattern.fullmatch(s)), None)


def _is_text_column(ws, letter: str) -> bool:
    """Every filled data cell is text that is not a date: AFI's column E repeats the J120 header
    above a formula's text output ("17/09/2026 / remaining days"), not above dates."""
    filled = [v for v in (ws[f"{letter}{i}"].value for i in range(FIRST_ROW, LAST_ROW + 1))
              if not (v is None or (isinstance(v, str) and not v.strip()))]
    return bool(filled) and all(isinstance(v, str) and parse_date(v) is None for v in filled)


def find_afi_j_columns(ws) -> dict[str, str]:
    """Column letter of AFI's own J60/J90/J120/J120-45 columns, by header (see _J_PATTERNS).
    When a header appears over several columns, the ones holding only non-date text are set aside;
    if more than one column is still left, the header is ambiguous and the comparison stops."""
    candidates: dict[str, list[str]] = {}
    for row in ws.iter_rows(min_row=1, max_row=FIRST_ROW - 1):
        for c in row:
            if isinstance(c.value, str) and (key := header_key(c.value)):
                if c.column_letter not in candidates.setdefault(key, []):
                    candidates[key].append(c.column_letter)
    found: dict[str, str] = {}
    for key, letters in candidates.items():
        kept = [x for x in letters if not _is_text_column(ws, x)] if len(letters) > 1 else letters
        if len(kept) != 1:
            raise AfiComparisonError(
                f"ambiguous AFI header for {key}: columns {' and '.join(letters)}")
        found[key] = kept[0]
    return found


def _afi_side(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return "empty"
    if isinstance(v, datetime):
        d = parse_date(v)
        return d.date() if d else "empty"
    if isinstance(v, str):
        d = parse_date(v)
        return d.date() if d else "unparseable"
    return "unparseable"


def compare_with_afi_sheet(raw_dir, today=None) -> list[dict]:
    """Read-only: every (row, milestone) where AFI's J-date and ours differ."""
    ws = openpyxl.load_workbook(Path(raw_dir) / "suivi_ao_2026.xlsx", data_only=True)[SHEET]
    letters = find_afi_j_columns(ws)
    if "j120" not in letters:
        raise AfiComparisonError("AFI J120 column not found")
    parsed = {r["row"]: r for r in _parse_rows(ws)}
    out, compared_j120 = [], 0
    tender_afi: dict[str, object] = {}   # AFI's J-values on the current tender's first row
    for i in range(FIRST_ROW, LAST_ROW + 1):
        r = parsed.get(i)
        n_cell = ws[f"{COLS['n']}{i}"].value
        lot_row = r is not None and (n_cell is None or (isinstance(n_cell, str) and not n_cell.strip()))
        if r is not None and not lot_row:
            tender_afi = {}
        ms, ours_state = None, "empty"
        if r is not None and r["opening"]:
            try:
                ms = j120_milestones(r["opening"]).value
            except OverflowError:
                ours_state = "unparseable"
        elif r is not None:
            raw = ws[f"{COLS['opening']}{i}"].value
            blank = raw is None or (isinstance(raw, str) and not raw.strip())
            placeholder = isinstance(raw, datetime) and raw.year < 2000
            if not blank and not placeholder:
                ours_state = "unparseable"
        for k, letter in letters.items():
            ours = ms[k] if ms is not None else ours_state
            afi = _afi_side(ws[f"{letter}{i}"].value)
            # AFI leaves shared cells blank on lot rows (DATA_NOTES): an empty J-cell there inherits
            # the tender row's value, exactly as our side inherits the opening date
            if lot_row and afi == "empty" and k in tender_afi:
                afi = tender_afi[k]
            elif r is not None and not lot_row:
                tender_afi[k] = afi
            if ours == "empty" and afi == "empty":
                continue
            if k == "j120":
                compared_j120 += 1
            if isinstance(ours, date) and isinstance(afi, date) and ours == afi:
                continue
            out.append({"row": i, "milestone": k, "ours": ours, "afi": afi})
    if compared_j120 == 0:
        raise AfiComparisonError("no AFI J120 values compared")
    return out


def afi_mismatch_keys(raw_dir) -> tuple[list[tuple[int, str]] | None, str | None]:
    """compare_with_afi_sheet reduced to (row, milestone) pairs; errors become safe messages."""
    try:
        return sorted((m["row"], m["milestone"]) for m in compare_with_afi_sheet(raw_dir)), None
    except AfiComparisonError as e:  # message is safe by construction
        return None, str(e)
    except Exception as e:  # anything else: type name only
        return None, f"comparison crashed: {type(e).__name__}"
