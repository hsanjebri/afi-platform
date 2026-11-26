"""Importer prototype for AFI's 2026 annual procurement plan (المخطط التقديري السنوي 2026).

Writes clean/plan_2026.json: tenders (sheet طلبات العروض) and consultations (sheet الإستشارات),
with planned months as YYYY-MM.

Usage: python3 -I import_plan.py <raw_dir> <out_dir>
"""
import json
import re
import sys
from pathlib import Path

import openpyxl

MONTHS = {"جانفي": 1, "حانفي": 1, "فيفري": 2, "مارس": 3, "أفريل": 4, "ماي": 5, "جوان": 6,
          "جويلية": 7, "أوت": 8, "سبتمبر": 9, "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12}

TENDER_STEPS = ["prepare_specifications", "publish", "open_offers", "purchasing_commission",
                "send_to_markets_commission", "markets_commission_answer", "publish_results",
                "notify", "start_works"]
CONSULT_STEPS = ["prepare_specifications", "publish", "open_offers", "purchasing_commission",
                 "send_to_ceo", "ceo_opinion", "publish_results", "notify", "start_works"]


def month(v):
    """'جويلية وأوت 2026' -> first month found; returns 'YYYY-MM' or None."""
    if v is None:
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    year = re.search(r"(20\d\d)", s)
    for name, m in MONTHS.items():
        if name in s and year:
            return f"{year.group(1)}-{m:02d}"
    return None


def read_sheet(ws, first_row, steps, kind):
    out = []
    for r in range(first_row, ws.max_row + 1):
        n = ws.cell(r, 1).value
        if not isinstance(n, (int, float)):
            continue
        row = {"n": int(n), "kind": kind, "object": (ws.cell(r, 2).value or "").strip(),
               "estimated_cost_kdt": ws.cell(r, 3).value, "duration_days": ws.cell(r, 4).value}
        if kind == "tender":
            row.update(method=ws.cell(r, 5).value, procedure=ws.cell(r, 6).value,
                       funding=ws.cell(r, 7).value, first_step_col=8)
        else:
            row.update(funding=ws.cell(r, 5).value, first_step_col=6)
        c0 = row.pop("first_step_col")
        row["planned"] = {step: month(ws.cell(r, c0 + i).value) for i, step in enumerate(steps)}
        out.append(row)
    return out


def main(raw_dir, out_dir):
    wb = openpyxl.load_workbook(Path(raw_dir) / "plan_previsionnel_2026.xlsx", data_only=True)
    data = {"tenders": read_sheet(wb["طلبات العروض"], 9, TENDER_STEPS, "tender"),
            "consultations": read_sheet(wb["الإستشارات"], 1, CONSULT_STEPS, "consultation")}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan_2026.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


if __name__ == "__main__":
    d = main(sys.argv[1], sys.argv[2])
    print(len(d["tenders"]), "tenders,", len(d["consultations"]), "consultations")
