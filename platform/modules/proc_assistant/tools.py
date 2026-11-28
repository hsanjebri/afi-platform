"""Read-only tools of the briefing agent over `proc_contracts` and `proc_or`.

Every tool returns a `BriefingOutput`: a summary and one line per fact, all built by code (lot, risk with the
label `proc_or` gives it, blocking step, date). Nothing in a line is left for a model to complete, and no
bidder name, amount or estimate is copied. A tool never writes anything: it reads and formats.

The functions take expanded keyword arguments, one per field of their input model, the way the agent
skeleton calls a tool. A lot whose risk cannot be computed is listed, first and never cut, with no number.
"""
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, Field

from modules.agent.contract import MAX_FACTS
from modules.proc_assistant import labels
from modules.proc_assistant.labels import DATE_UNSPECIFIED, lang_of, lot_label
from modules.proc_contracts import contract as contracts
from modules.proc_or import contract as or_contract
from modules.proc_or.contract import (
    OPEN_STATUSES, LotRisk, ORSettings, ORSettingsChanges, ScheduleRequest, TenderRisk, WhatIfRequest,
)

MAX_LINES = 10                  # computed lines per answer; "non calculable" lines are never cut
MAX_UNCOMPUTED_LINES = 150      # past this, "non calculable" lots are grouped one line per tender
AT_RISK_THRESHOLD = 0.5         # internal threshold, the same default as `proc_or.save_all`
FACT_BUDGET = MAX_FACTS - 1     # facts one answer may hold besides its summary (skeleton's limit)
OR_SETTINGS: ORSettings | None = None   # passed to every proc_or call; tests lower `n_runs`


class BriefingLine(BaseModel):
    line: str          # one fact built by code, opaque to the model


class BriefingOutput(BaseModel):
    summary: str       # counts and the simulation notice, built by code
    items: list[BriefingLine]


class ContextOnly(BaseModel):
    language: str


class TenderInput(BaseModel):
    tender: int = Field(ge=1)
    language: str


class WhatIfInput(BaseModel):
    evaluation_max_days: int = Field(ge=0)
    language: str


# ---- small formatting helpers (words from labels, numbers and dates from code) -------------------------------
def _out(summary: str, lines: list[str]) -> BriefingOutput:
    return BriefingOutput(summary=summary, items=[BriefingLine(line=x) for x in lines])


def _plural(k: int, one: str, many: str) -> str:
    """French agreement: 0 and 1 take the singular."""
    return f"{k} {one if k < 2 else many}"


def _day(value: date | None, language: str) -> str:
    return value.isoformat() if value is not None else DATE_UNSPECIFIED[lang_of(language)]


def _uncomputable(label: str, language: str) -> str:
    if lang_of(language) == "ar":
        return f"{label} : تعذّر حساب الخطر : بيانات ناقصة"
    return f"{label} : risque non calculable : données manquantes"


def _lot_sort_key(lot_id: str) -> tuple[int, int]:
    head, _, tail = lot_id.partition(".")
    return (int(head) if head.isdigit() else 0, int(tail) if tail.isdigit() else 0)


def _risk_text(risk: LotRisk, language: str) -> str:
    return labels.localise_risk(risk.risk_display, language)


def _j120_text(value: date | None, language: str) -> str:
    if lang_of(language) == "ar":
        return f"أجل J120 بتاريخ {value.isoformat()}" if value else f"أجل J120 : {DATE_UNSPECIFIED['ar']}"
    return f"J120 le {value.isoformat()}" if value else f"J120 : {DATE_UNSPECIFIED['fr']}"


def _risk_line(risk: LotRisk, step: str | None, language: str, projected: date | None = None,
               with_projection: bool = False) -> str:
    label = lot_label(risk.n, risk.lot_id, language)
    expired = "expired" in risk.flags
    ar = lang_of(language) == "ar"
    parts = [f"{label} : " + (f"الخطر {_risk_text(risk, language)}" if ar else f"risque {_risk_text(risk, language)}")]
    if expired:
        parts.append(labels.SAVE_STATUS["expired"][lang_of(language)])
    parts.append(("المرحلة المعطلة : " if ar else "étape bloquante : ") + labels.step_label(step, language))
    parts.append(_j120_text(risk.j120, language))
    if with_projection:
        parts.append(("التوقيع المتوقع " if ar else "signature projetée le ") + _day(projected, language)
                     if projected else ("التوقيع المتوقع : " if ar else "signature projetée : ")
                     + DATE_UNSPECIFIED[lang_of(language)])
    return ("، " if ar else ", ").join(parts)


def _simulated_note(risks: list[LotRisk], language: str) -> str:
    return " " + labels.SIMULATED_NOTE[lang_of(language)] if any(r.simulated and r.risk is not None for r in risks) else ""


class _Steps:
    """Blocking step per lot, from `tender_risk(n)`; one call per tender, each inside its own `try`."""

    def __init__(self, cache: dict[int, TenderRisk | None] | None = None) -> None:
        self.cache: dict[int, TenderRisk | None] = cache if cache is not None else {}

    def tender(self, n: int) -> TenderRisk | None:
        if n not in self.cache:
            try:
                self.cache[n] = or_contract.tender_risk(n, OR_SETTINGS)
            except Exception:
                self.cache[n] = None
        return self.cache[n]

    def step_of(self, risk: LotRisk) -> str | None:
        tender = self.tender(risk.n)
        if tender is not None:
            for path in tender.critical_paths:
                if path.lot_id == risk.lot_id and path.remaining_bottleneck_step:
                    return path.remaining_bottleneck_step
        return risk.current_step or None

    def projected_of(self, risk: LotRisk) -> date | None:
        tender = self.tender(risk.n)
        if tender is not None:
            for path in tender.critical_paths:
                if path.lot_id == risk.lot_id:
                    return path.projected_signature
        return None


# ---- lots_at_risk -------------------------------------------------------------------------------------------
@dataclass
class _Open:
    lot_id: str
    n: int
    risk: LotRisk | None
    tender_risk: TenderRisk | None = field(default=None, repr=False)


def _open_lots() -> tuple[list[_Open], dict[int, TenderRisk | None]]:
    """Every open lot with its risk (None when it cannot be computed), and the `tender_risk` results already got."""
    try:
        risks, _ = or_contract.open_lot_risks(OR_SETTINGS)
        return [_Open(r.lot_id, r.n, r if r.risk is not None else None) for r in risks
                if r.status in OPEN_STATUSES], {}
    except Exception:
        pass
    # the portfolio call failed (one incomplete lot is enough): go tender by tender
    by_tender: dict[int, list[str]] = {}
    for lot in contracts.list_tenders():
        if lot.status in OPEN_STATUSES:
            by_tender.setdefault(lot.n, []).append(lot.id)
    cache: dict[int, TenderRisk | None] = {}
    opened: list[_Open] = []
    for n, ids in by_tender.items():
        try:
            tender = or_contract.tender_risk(n, OR_SETTINGS)
        except Exception:
            tender = None
        cache[n] = tender
        known = {r.lot_id: r for r in tender.lots} if tender is not None else {}
        for lot_id in ids:
            risk = known.get(lot_id)
            opened.append(_Open(lot_id, n, risk if risk is not None and risk.risk is not None else None))
    return opened, cache


def _is_at_risk(risk: LotRisk) -> bool:
    return risk.risk is not None and (risk.risk >= AT_RISK_THRESHOLD or "expired" in risk.flags)


def _not_listed(k: int, m: int, language: str) -> str:
    if lang_of(language) == "ar":
        return f"غير مدرجة : عدد الأقساط المعرضة للخطر : {k}؛ عدد الأقساط التي تعذّر حساب خطرها : {m}"
    return (f"Non listés : {_plural(k, 'lot à risque', 'lots à risque')} ; "
            f"{_plural(m, 'lot non calculable', 'lots non calculables')}")


def _uncomputed_lines(items: list[_Open], language: str) -> list[tuple[int, str]]:
    """One (tender, line) per lot, or per tender past MAX_UNCOMPUTED_LINES."""
    items = sorted(items, key=lambda x: _lot_sort_key(x.lot_id))
    if len(items) <= MAX_UNCOMPUTED_LINES:
        return [(x.n, _uncomputable(lot_label(x.n, x.lot_id, language), language)) for x in items]
    per_tender: dict[int, int] = {}
    for x in items:
        per_tender[x.n] = per_tender.get(x.n, 0) + 1
    lines = []
    for n in sorted(per_tender):
        k = per_tender[n]
        if lang_of(language) == "ar":
            lines.append((n, f"طلب العروض {n} : {k} أقساط، تعذّر حساب الخطر : بيانات ناقصة"))
        else:
            lines.append((n, f"AO {n} : {_plural(k, 'lot', 'lots')}, risque non calculable : données manquantes"))
    return lines


def _further_tenders(k: int, language: str) -> str:
    if lang_of(language) == "ar":
        return f"طلبات عروض أخرى فيها أقساط تعذّر حساب خطرها : {k}"
    return f"{_plural(k, 'autre AO a', 'autres AO ont')} des lots dont le risque n'est pas calculable"


def lots_at_risk(language: str) -> BriefingOutput:
    opened, cache = _open_lots()
    uncomputed = [x for x in opened if x.risk is None]
    computed = [x.risk for x in opened if x.risk is not None]
    at_risk = sorted((r for r in computed if _is_at_risk(r)),
                     key=lambda r: (-r.risk, r.days_left if r.days_left is not None else 10 ** 9,
                                    _lot_sort_key(r.lot_id)))
    shown, cut = at_risk[:MAX_LINES], max(0, len(at_risk) - MAX_LINES)
    steps = _Steps(cache)
    tail = [_risk_line(r, steps.step_of(r), language) for r in shown]
    if cut:
        tail.append(_not_listed(cut, 0, language))
    pairs = _uncomputed_lines(uncomputed, language)
    room = FACT_BUDGET - len(tail)          # what the "non calculable" lines may take; never cut silently
    truncated = len(pairs) > room
    if truncated:
        kept = pairs[:max(0, room - 1)]
        left_out = len({n for n, _ in pairs[len(kept):]})
        head = [line for _, line in kept] + [_further_tenders(left_out, language)]
    else:
        head = [line for _, line in pairs]
    lines = head + tail
    if lang_of(language) == "ar":
        summary = (f"عدد الأقساط المعرضة للخطر : {len(at_risk)}؛ عدد الأقساط المفتوحة : {len(opened)}؛ "
                   f"عدد الأقساط التي تعذّر حساب خطرها : {len(uncomputed)}.")
        if truncated:
            summary += " القائمة الكاملة في قائمة المراقبة بلوحة القيادة."
    else:
        summary = (f"{_plural(len(at_risk), 'lot à risque', 'lots à risque')} sur {len(opened)} ouverts ; "
                   f"{_plural(len(uncomputed), 'lot non calculable', 'lots non calculables')}.")
        if truncated:
            summary += " La liste complète est dans la liste de surveillance du tableau de bord."
    return _out(summary + _simulated_note(computed, language), lines)


# ---- tender_status ------------------------------------------------------------------------------------------
def tender_status(tender: int, language: str) -> BriefingOutput:
    label = lot_label(tender, str(tender), language)
    try:
        result = or_contract.tender_risk(tender, OR_SETTINGS)
    except Exception:
        return _out(_uncomputable(label, language), [])
    if result is None:
        text = f"{label} : الصفقة غير موجودة" if lang_of(language) == "ar" else f"{label} : marché introuvable"
        return _out(text, [])
    steps = _Steps({tender: result})
    lines: list[str] = []
    others: list[str] = []
    for risk in sorted(result.lots, key=lambda r: _lot_sort_key(r.lot_id)):
        lot = lot_label(risk.n, risk.lot_id, language)
        if risk.status not in OPEN_STATUSES:
            word = labels.status_label(risk.status, language)
            others.append(f"{lot} : {'الحالة' if lang_of(language) == 'ar' else 'statut'} {word}")
        elif risk.risk is None:
            lines.append(_uncomputable(lot, language))
        else:
            others.append(_risk_line(risk, steps.step_of(risk), language, steps.projected_of(risk), True))
    count = len(result.lots)
    if lang_of(language) == "ar":
        summary = f"{label} : عدد الأقساط {count}."
    else:
        summary = f"{label} : {_plural(count, 'lot suivi', 'lots suivis')}."
    return _out(summary + _simulated_note(result.lots, language), lines + others)


# ---- save proposals -----------------------------------------------------------------------------------------
# the alternatives come from `proc_or` in French: in Arabic the prefix says so
RECOMMENDATION = {"fr": "Recommandation (à confirmer) : ", "ar": "توصية للتأكيد (النص بالفرنسية) : "}


def _save_lines(result: or_contract.SaveResult, language: str) -> list[str]:
    lang = lang_of(language)
    lot = lot_label(result.n, result.lot_id, language)
    status = labels.lookup(labels.SAVE_STATUS, result.status, language)
    if result.current_risk is None:
        current = "تعذّر حساب الخطر" if lang == "ar" else "risque non calculable"
    else:
        current = labels.localise_risk(result.current_display, language)
    head = f"{lot} : {status}"
    head += f"، الخطر الحالي {current}" if lang == "ar" else f", risque actuel {current}"
    if result.options:
        option = result.options[0]
        actions = ("؛ " if lang == "ar" else " ; ").join(
            labels.save_action_text(a.lever, a.on, a.days, language) for a in option.actions)
        after = labels.localise_risk(option.risk_display, language)
        head += (f"؛ الإجراءات : {actions}؛ الخطر بعد الإجراءات {after}" if lang == "ar"
                 else f" ; actions : {actions} ; risque avec ces actions {after}")
    lines = [head]
    for text in result.alternatives:
        lines.append(f"{RECOMMENDATION[lang]}{text} ({lot})")
    return lines


def _save_output(results: list[or_contract.SaveResult], language: str, empty: str | None = None) -> BriefingOutput:
    shown, cut = results[:MAX_LINES], max(0, len(results) - MAX_LINES)
    lines = [line for r in shown for line in _save_lines(r, language)]
    if cut:
        lines.append(f"غير مدرجة : {cut} أقساط" if lang_of(language) == "ar"
                     else f"Non listés : {_plural(cut, 'lot', 'lots')}")
    saved = sum(1 for r in results if r.status == "saved")
    if empty is not None and not results:
        return _out(empty, [])
    if lang_of(language) == "ar":
        summary = f"الأقساط المفحوصة : {len(results)}؛ القابلة للإنقاذ : {saved}. الإجراءات مقترحات تُؤكَّد من قبل الإدارة."
    else:
        summary = (f"{_plural(len(results), 'lot examiné', 'lots examinés')} ; "
                   f"{_plural(saved, 'peut être sauvé', 'peuvent être sauvés')}. "
                   "Propositions simulées, à confirmer par la Direction.")
    return _out(summary, lines)


def save_tender_options(tender: int, language: str) -> BriefingOutput:
    results = or_contract.save_tender(tender, AT_RISK_THRESHOLD, OR_SETTINGS)
    label = lot_label(tender, str(tender), language)
    unknown = f"{label} : الصفقة غير موجودة" if lang_of(language) == "ar" else f"{label} : marché introuvable"
    return _save_output(results, language, empty=unknown)


def save_all_options(language: str) -> BriefingOutput:
    return _save_output(or_contract.save_all(AT_RISK_THRESHOLD, OR_SETTINGS), language)


# ---- commission_schedule ------------------------------------------------------------------------------------
def commission_schedule(language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    result = or_contract.schedule(ScheduleRequest(settings=OR_SETTINGS or ORSettings()))
    ordered = sorted(result.assignments, key=lambda a: (not a.expired, a.j120, _lot_sort_key(a.lot_id)))
    shown, cut = ordered[:MAX_LINES], max(0, len(ordered) - MAX_LINES)
    lines = []
    for a in shown:
        parts = [lot_label(a.n, a.lot_id, language) + " : "]
        pieces = []
        if a.needs_commission:
            pieces.append((f"جلسة اللجنة " if ar else "commission le ") + _day(a.commission_session, language))
        pieces.append((f"جلسة المجلس " if ar else "conseil le ") + _day(a.board_session, language))
        pieces.append(("التوقيع المتوقع " if ar else "signature projetée le ") + _day(a.projected_signature, language))
        pieces.append(_j120_text(a.j120, language))
        if a.expired:
            pieces.append(labels.SAVE_STATUS["expired"][lang_of(language)])
        lines.append(parts[0] + ("، " if ar else ", ").join(pieces))
    if cut:
        lines.append(f"غير مدرجة : {cut} أقساط" if ar else f"Non listés : {_plural(cut, 'lot', 'lots')}")
    solver = labels.lookup(labels.SOLVER_STATUS, result.solver_status, language)
    expired = sum(1 for a in result.assignments if a.expired)
    if ar:
        summary = (f"جدول الجلسات المحاكى (الحل : {solver}) : الأقساط {len(result.assignments)}؛ "
                   f"المنتهية صلاحيتها {expired}.")
    else:
        summary = (f"Calendrier des séances (simulé), solveur : {solver} ; "
                   f"{_plural(len(result.assignments), 'lot à placer', 'lots à placer')} ; "
                   f"{_plural(expired, 'offre expirée', 'offres expirées')}.")
    return _out(summary, lines)


# ---- what_if_evaluation -------------------------------------------------------------------------------------
def what_if_evaluation(evaluation_max_days: int, language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    sim = labels.SIMULATED_WORD[lang_of(language)]
    base = OR_SETTINGS or ORSettings()
    result = or_contract.what_if(WhatIfRequest(
        base=base, changes=ORSettingsChanges(evaluation_max_days=evaluation_max_days)))
    saved_ids = set(result.saved_by_risk)
    changed = [d for d in result.lots
               if (d.old_risk, d.old_simulated) != (d.new_risk, d.new_simulated)]
    changed.sort(key=lambda d: (d.lot_id not in saved_ids, d.delta if d.delta is not None else 0.0,
                                _lot_sort_key(d.lot_id)))
    none_text = "تعذّر الحساب" if ar else "non calculable"

    def shown(display: str, risk: float | None) -> str:
        return none_text if risk is None else labels.localise_risk(display, language)

    lines = []
    for d in changed[:MAX_LINES]:
        text = (f"{lot_label(d.n, d.lot_id, language)} : "
                f"{'الخطر' if ar else 'risque'} {shown(d.old_display, d.old_risk)} ← {shown(d.new_display, d.new_risk)}"
                if ar else
                f"{lot_label(d.n, d.lot_id, language)} : risque {shown(d.old_display, d.old_risk)} "
                f"→ {shown(d.new_display, d.new_risk)}")
        if d.lot_id in saved_ids:
            text += "، خرج من منطقة الخطر" if ar else ", sort de la zone de risque"
        lines.append(text)
    cut = max(0, len(changed) - MAX_LINES)
    if cut:
        lines.append(f"غير مدرجة : {cut} أقساط" if ar else f"Non listés : {_plural(cut, 'lot', 'lots')}")
    old, new = f"{result.expected_expirations_old:.1f}", f"{result.expected_expirations_new:.1f}"
    if ar:
        summary = (f"السقف المختبر لمدة التقييم : {evaluation_max_days} يوما. الانتهاءات المتوقعة : "
                   f"{old} ({sim}) مقابل {new} ({sim}). الأقساط التي تخرج من منطقة الخطر : {len(saved_ids)} "
                   f"من أصل {len(changed)} تتغير مخاطرها.")
    else:
        summary = (f"Plafond d'évaluation testé : {_plural(evaluation_max_days, 'jour', 'jours')}. "
                   f"Expirations attendues : {old} ({sim}) contre {new} ({sim}). "
                   f"{_plural(len(saved_ids), 'lot sort', 'lots sortent')} de la zone de risque "
                   f"sur {_plural(len(changed), 'lot dont le risque change', 'lots dont le risque change')}.")
    return _out(summary, lines)


# ---- current_alerts -----------------------------------------------------------------------------------------
def _alert_line(alert: contracts.Alert, stored_id: int | None, language: str) -> str:
    ar = lang_of(language) == "ar"
    lang = lang_of(language)
    if alert.days_left >= 0:
        left = f"متبقي {alert.days_left} يوما" if ar else _plural(alert.days_left, "jour restant", "jours restants")
    else:
        left = (f"متأخرة بـ {-alert.days_left} يوما" if ar
                else f"dépassée de {_plural(-alert.days_left, 'jour', 'jours')}")
    kind = labels.RULE_KIND[alert.kind][lang]
    if alert.rule_status == "to_confirm":
        kind += f" ({labels.TO_CONFIRM[lang]})"
    pieces = [labels.lookup(labels.MILESTONE, alert.milestone, language),
              (f"تاريخ الاستحقاق {alert.due.isoformat()}" if ar else f"échéance le {alert.due.isoformat()}"),
              left,
              (f"المستوى {labels.lookup(labels.ALERT_LEVEL, alert.level, language)}" if ar
               else f"niveau {labels.lookup(labels.ALERT_LEVEL, alert.level, language)}"),
              kind]
    if stored_id is not None:
        pieces.append(f"تنبيه {stored_id}" if ar else f"alerte {stored_id}")
    return f"{lot_label(alert.n, alert.lot_id, language)} : " + ("، " if ar else ", ").join(pieces)


def current_alerts(language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    alerts = contracts.list_alerts()
    try:
        stored = {s.alert_key: s.id for s in contracts.list_stored_alerts() if s.id is not None}
    except Exception:
        stored = {}
    shown, cut = alerts[:MAX_LINES], max(0, len(alerts) - MAX_LINES)
    lines = [_alert_line(a, stored.get(f"{a.lot_id}:{a.milestone}"), language) for a in shown]
    if cut:
        lines.append(f"غير مدرجة : {cut} تنبيهات" if ar else f"Non listées : {_plural(cut, 'alerte', 'alertes')}")
    summary = (f"التنبيهات النشطة : {len(alerts)}." if ar
               else f"{_plural(len(alerts), 'alerte active', 'alertes actives')}.")
    return _out(summary, lines)


# ---- open_portfolio -----------------------------------------------------------------------------------------
def open_portfolio(language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    open_lots = [t for t in contracts.list_tenders() if t.status in OPEN_STATUSES]
    per_status = [(s, sum(1 for t in open_lots if t.status == s)) for s in OPEN_STATUSES]
    parts = [f"{labels.status_label(s, language)} {k}" if ar else f"{k} {labels.status_label(s, language)}"
             for s, k in per_status if k]
    if ar:
        summary = f"الأقساط المفتوحة : {len(open_lots)}" + (" (" + "، ".join(parts) + ")" if parts else "") + "."
    else:
        summary = (f"{_plural(len(open_lots), 'lot ouvert', 'lots ouverts')}"
                   + (" (" + " ; ".join(parts) + ")" if parts else "") + ".")
    return _out(summary, [])
