"""The answer built by code from a tool output: used whenever a model reply is rejected, a model is not
available, or a draft is refused. Same facts, no model words.

Three formats are supported (#156):
- standard (default): header + summary + one bullet per item
- short:              header + summary + at most SHORT_MAX_ITEMS bullets
- detailed:           header + summary + all bullets (each item on its own paragraph)
- table:              header + a §TABLE§ block whose rows are tab-separated fact tokens

A route with a single fact (e.g. open_portfolio summary only) always returns a normal answer, never an empty table.
"""
import re

from modules.agent.contract import Fact
from modules.proc_assistant.labels import lang_of
from modules.proc_assistant.tools import BriefingLine, BriefingOutput

SHORT_MAX_ITEMS = 3   # maximum items shown in "short" format
TABLE_MARKER = "§TABLE§"   # web detects this prefix to render a <table>

TEXTS: dict[str, dict[str, str]] = {
    "fallback": {
        "fr": "Voici la réponse établie par le code à partir des données des marchés.",
        "ar": "هذا هو الجواب الذي أعده النظام آليا انطلاقا من بيانات الصفقات.",
        "en": "Here is the answer established by the code from the tender data.",
    },
    "no_model": {
        "fr": "Pas de modèle local disponible ; voici les marchés à risque établis par le code.",
        "ar": "لا يوجد نموذج محلي متاح ؛ هذه هي الصفقات المعرضة للخطر كما أعدها النظام آليا.",
        "en": "No local model is available; here are the tenders at risk established by the code.",
    },
    "rejected": {
        "fr": "La rédaction proposée n'a pas pu être vérifiée ; voici la réponse établie par le code.",
        "ar": "تعذّر التحقق من الصياغة المقترحة ؛ هذا هو الجواب الذي أعده النظام آليا.",
        "en": "The proposed wording could not be validated by the check; here is the answer established by the code.",
    },
    "data_unavailable": {
        "fr": "Les données des marchés sont indisponibles.",
        "ar": "بيانات الصفقات غير متاحة.",
        "en": "The tender data is unavailable.",
    },
    "draft_prepared": {
        "fr": "Le projet de relance est prêt, « projet à valider » : une personne doit le valider, rien n'est envoyé.",
        "ar": "تم إعداد مشروع تذكير « مشروع للمصادقة » : يجب أن يصادق عليه شخص، ولم يُرسل أي شيء.",
        "en": "The reminder draft is ready, draft to be validated: a person must validate it, nothing is sent.",
    },
    "short_truncated": {
        "fr": "Résumé des {n} premiers éléments sur {total}.",
        "ar": "ملخص أوّل {n} عناصر من أصل {total}.",
        "en": "Summary of the first {n} items out of {total}.",
    },
}
HEADER_KEYS = ("fallback", "no_model", "rejected")


# ---------------------------------------------------------------------------
# Table rendering helpers
# ---------------------------------------------------------------------------

_SEP_AR = "، "
_SEP = ", "

_TABLE_HEADERS: dict[str, dict[str, str]] = {
    "label":   {"fr": "Lot",         "ar": "القسط",      "en": "Lot"},
    "risk":    {"fr": "Risque",      "ar": "الخطر",      "en": "Risk"},
    "step":    {"fr": "Étape",       "ar": "المرحلة",    "en": "Step"},
    "j120":    {"fr": "J120",        "ar": "J120",       "en": "J120"},
    "status":  {"fr": "Statut",      "ar": "الحالة",     "en": "Status"},
    "details": {"fr": "Détails",     "ar": "التفاصيل",   "en": "Details"},
}

# Column layout per briefing route: list of _TABLE_HEADERS keys, length = expected facts per item + 1 (label)
# If the route is unknown or items don't match, falls back to generic [label, details, details, ...]
_ROUTE_COLUMNS: dict[str, list[str]] = {
    "at_risk":     ["label", "risk", "step", "j120"],
    "tender":      ["label", "status", "step", "j120"],
    "save_tender": ["label", "risk", "step", "details"],
    "save_all":    ["label", "risk", "step", "details"],
    "alerts":      ["label", "status", "step", "j120"],
    "schedule":    ["label", "step", "j120"],
    "portfolio":   ["label", "status", "details"],
}


def _split_item(line: str, language: str) -> tuple[str, list[str]]:
    """Split `label : fact1, fact2, ...` into (label, [fact1, fact2, ...]).
    Arabic lines use `، ` as separator within the fact part."""
    ar = lang_of(language) == "ar"
    sep_before = " : "
    if sep_before not in line:
        return line, []
    label, _, rest = line.partition(sep_before)
    sep = _SEP_AR if ar else _SEP
    facts = [f.strip() for f in rest.split(sep) if f.strip()]
    return label.strip(), facts


def _item_to_row(label: str, facts: list[str]) -> list[str]:
    """A table row: [label, fact1, fact2, ...] as tab-free strings."""
    return [label] + [f.replace("\t", " ") for f in facts]


def _column_of(fact: str, language: str) -> str:
    """Which column a fact string belongs to, by its leading keyword. Falls back to `details`."""
    lowered = fact.lower()
    if lowered.startswith(("risque", "risk ", "الخطر")):
        return "risk"
    if lowered.startswith(("étape", "etape", "blocking step", "المرحلة")):
        return "step"
    if lowered.startswith(("j120", "أجل j120")):
        return "j120"
    if lowered.startswith(("statut", "status", "الحالة")):
        return "status"
    return "details"


def _build_table(output: BriefingOutput, language: str, route: str | None = None) -> str:
    """Render items as a §TABLE§ block.
    Columns come from the route when known (#156 P3), else from each fact's leading keyword.
    Format: §TABLE§\nheader\t...\nrow\t...
    Returns "" when there are fewer than two items — a single fact is never a table (done-when 3)."""
    if len(output.items) < 2:
        return ""
    rows: list[list[str]] = []
    for item in output.items:
        label, facts = _split_item(item.line, language)
        rows.append(_item_to_row(label, facts))
    lang = lang_of(language)
    # decide the column list: route layout when every row matches its width, else classify each fact
    layout = _ROUTE_COLUMNS.get(route or "")
    if layout and all(len(r) == len(layout) for r in rows):
        keys = layout
    else:
        keys: list[str] = ["label"]
        seen: set[str] = set()
        for r in rows:
            for fact in r[1:]:
                col = _column_of(fact, language)
                if col not in seen:
                    seen.add(col)
                    keys.append(col)
        if len(keys) == 1:  # no facts at all: one details column
            keys.append("details")
    header = [_TABLE_HEADERS[k][lang] for k in keys]
    padded = [r + [""] * (len(keys) - len(r)) for r in rows]
    all_rows = [header] + padded
    return TABLE_MARKER + "\n" + "\n".join("\t".join(cell for cell in row) for row in all_rows)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# Rule anchors attached by the detailed format (#156 P2):
# When a line names J120, art. 72 or art. 50, the rule and article are appended as an indented note.
_DETAILED_RULES: dict[str, dict[str, str]] = {
    "j120": {
        "fr": "  ↳ Règle contractuelle J120 : validité des offres = ouverture + 121 jours",
        "ar": "  ↳ قاعدة عقدية J120 : صلاحية العروض = الفتح + 121 يوما",
        "en": "  ↳ Contractual rule J120: offer validity = opening + 121 days",
    },
    "art72": {
        "fr": "  ↳ Art. 72 : la commission émet son avis dans les 20 jours calendaires après réception du dossier complet",
        "ar": "  ↳ الفصل 72 : تُصدر اللجنة رأيها في 20 يوما من استلام الملف الكامل",
        "en": "  ↳ Art. 72: the commission issues its opinion within 20 calendar days of receiving the complete file",
    },
}

_J120_RE = re.compile(r"\bj120\b", re.IGNORECASE)
_ART72_RE = re.compile(r"\bart\.?\s*72\b|الفصل\s+72", re.IGNORECASE)


def _rule_lines(output: BriefingOutput, language: str) -> list[str]:
    """Extra anchor lines appended in detailed format: one per rule found across all items."""
    lang = lang_of(language)
    found: set[str] = set()
    for item in output.items:
        if _J120_RE.search(item.line):
            found.add("j120")
        if _ART72_RE.search(item.line):
            found.add("art72")
    return [_DETAILED_RULES[key][lang] for key in ("j120", "art72") if key in found]


def render(output: BriefingOutput, language: str, header_key: str | None = "fallback",
           fmt: str | None = None, route: str | None = None) -> str:
    """Render `output` in the requested format.

    - standard / None : header + summary + one bullet per item  (unchanged behaviour)
    - short           : header + summary + at most SHORT_MAX_ITEMS bullets
    - detailed        : header + summary + all bullets, each followed by the rule behind it (#156 P2)
    - table           : header + summary + §TABLE§ block; falls back to standard when < 2 items
    """
    lang = lang_of(language)
    parts: list[str] = []
    if header_key is not None:
        parts.append(TEXTS[header_key][lang])
    parts.append(output.summary)

    if fmt == "short":
        shown = output.items[:SHORT_MAX_ITEMS]
        total = len(output.items)
        parts.extend(f"• {item.line}" for item in shown)
        if total > SHORT_MAX_ITEMS:
            parts.append(TEXTS["short_truncated"][lang].format(n=SHORT_MAX_ITEMS, total=total))
    elif fmt == "detailed":
        parts.extend(f"• {item.line}" for item in output.items)
        parts.extend(_rule_lines(output, language))
    elif fmt == "table":
        table_block = _build_table(output, language, route=route)
        if table_block:
            parts.append(table_block)
        else:
            # < 2 items or no route: normal bullet rendering
            parts.extend(f"• {item.line}" for item in output.items)
    else:
        # standard (explicit reset) and None: all items as bullets
        parts.extend(f"• {item.line}" for item in output.items)

    return "\n".join(parts)


def output_from_facts(facts: list[Fact]) -> BriefingOutput:
    """Rebuild the output from the tool facts: the `summary` fact, then every `items.line` fact in token order.
    User facts and any other path are ignored."""
    tool_facts = [f for f in facts if f.source == "tool"]
    summary = next((f.display for f in tool_facts if f.path == "summary"), "")
    ordered = sorted((f for f in tool_facts if f.path == "items.line"), key=lambda f: int(f.token[2:-1]))
    return BriefingOutput(summary=summary, items=[BriefingLine(line=f.display) for f in ordered])
