"""Importer prototype for AFI's 2026 tender tracking sheet (جدول متابعة ... 2026).

Reads the raw .xlsx, cleans every row (one row per tender lot), and writes
clean/tenders_2026.json and clean/tenders_2026.csv.

Usage: python3 -I import_tracking.py <raw_dir> <out_dir>
"""
import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl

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

NATURE = {"عادية": "ordinary", "وفق الإجراءات المبسطة": "simplified", "إطارية": "framework"}
UNSUCCESSFUL = "غير مثمر"
SHARED_DATES = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation")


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


def main(raw_dir, out_dir, today=None):
    today = today or datetime.now()
    ws = openpyxl.load_workbook(Path(raw_dir) / "suivi_ao_2026.xlsx", data_only=True)[SHEET]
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
            if r[k] is None and cell("n") is None and k in SHARED_DATES:
                r[k] = current.get(k)
            if cell("n") is not None:
                current[k] = r[k]
        for k in ("commission_number", "commission_opinion", "board_number", "board_opinion"):
            v = cell(k)
            r[k] = str(v).strip() if v not in (None, "") else None
        aw = cell("awardee")
        r["awardee"] = aw.strip() if isinstance(aw, str) and aw.strip() else None
        r["amount_tnd"] = parse_amount(cell("amount"))

        # Rule visible in AFI's own formula: J120 = opening + 1 + 120 days.
        # The evaluation target and the DG flag are internal rules, active only after a person's validation (#62):
        # this standalone script does not know the rule state, so it emits no flag (the platform importer does).
        op = r["opening"]
        r["j60"] = op + timedelta(days=61) if op else None
        r["j90"] = op + timedelta(days=91) if op else None
        r["j120"] = op + timedelta(days=121) if op else None
        r["j120_minus_45"] = op + timedelta(days=76) if op else None
        se, er = r["sent_for_evaluation"], r["evaluation_report"]
        r["evaluation_days"] = ((er or today) - se).days if se else None
        r["dg_authorization_needed"] = None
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


if __name__ == "__main__":
    rows = main(sys.argv[1], sys.argv[2], today=datetime(2026, 11, 27))
    print(len(rows), "rows")
