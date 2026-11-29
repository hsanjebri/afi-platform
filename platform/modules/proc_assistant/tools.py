"""Read-only tools of the briefing agent over `proc_contracts` and `proc_or`.

Every tool returns a `BriefingOutput`: a summary and one line per fact, all built by code (lot, risk with the
label `proc_or` gives it, blocking step, date). Nothing in a line is left for a model to complete, and no
bidder name, amount or estimate is copied. A tool never writes anything: it reads and formats.

The functions take expanded keyword arguments, one per field of their input model, the way the agent
skeleton calls a tool. A lot whose risk cannot be computed is listed, first and never cut, with no number.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from modules.agent.contract import MAX_FACTS
from modules.proc_assistant import labels
from modules.proc_assistant.labels import DATE_UNSPECIFIED, lang_of, lot_label
from modules.proc_contracts import contract as contracts
from modules.proc_or import contract as or_contract
from modules.proc_or.contract import (
    MAX_LOTS_PER_CALL, OPEN_STATUSES, LotRisk, ORSettings, ORSettingsChanges, ScheduleRequest, WhatIfRequest,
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


def _plural_en(k: int, one: str, many: str) -> str:
    """English agreement: only 1 takes the singular."""
    return f"{k} {one if k == 1 else many}"


def _day(value: date | None, language: str) -> str:
    return value.isoformat() if value is not None else DATE_UNSPECIFIED[lang_of(language)]


def _uncomputable(label: str, language: str) -> str:
    if lang_of(language) == "ar":
        return f"{label} : تعذّر حساب الخطر : بيانات ناقصة"
    if lang_of(language) == "en":
        return f"{label} : risk cannot be computed : data missing"
    return f"{label} : risque non calculable : données manquantes"


def _lot_sort_key(lot_id: str) -> tuple[int, int]:
    head, _, tail = lot_id.partition(".")
    return (int(head) if head.isdigit() else 0, int(tail) if tail.isdigit() else 0)


def _risk_text(risk: LotRisk, language: str) -> str:
    return labels.localise_risk(risk.risk_display, language)


def _j120_text(value: date | None, language: str) -> str:
    if lang_of(language) == "ar":
        return f"أجل J120 بتاريخ {value.isoformat()}" if value else f"أجل J120 : {DATE_UNSPECIFIED['ar']}"
    if lang_of(language) == "en":
        return f"J120 on {value.isoformat()}" if value else f"J120 : {DATE_UNSPECIFIED['en']}"
    return f"J120 le {value.isoformat()}" if value else f"J120 : {DATE_UNSPECIFIED['fr']}"


def _risk_line(risk: LotRisk, step: str | None, language: str, projected: date | None = None,
               with_projection: bool = False) -> str:
    label = lot_label(risk.n, risk.lot_id, language)
    expired = "expired" in risk.flags
    ar = lang_of(language) == "ar"
    en = lang_of(language) == "en"
    parts = [f"{label} : " + (f"الخطر {_risk_text(risk, language)}" if ar else
                              f"risk {_risk_text(risk, language)}" if en else f"risque {_risk_text(risk, language)}")]
    if expired:
        parts.append(labels.SAVE_STATUS["expired"][lang_of(language)])
    parts.append(("المرحلة المعطلة : " if ar else "blocking step : " if en else "étape bloquante : ")
                 + labels.step_label(step, language))
    parts.append(_j120_text(risk.j120, language))
    if with_projection:
        parts.append(("التوقيع المتوقع " if ar else "projected signature on " if en else "signature projetée le ")
                     + _day(projected, language)
                     if projected else ("التوقيع المتوقع : " if ar else "projected signature : " if en
                                        else "signature projetée : ")
                     + DATE_UNSPECIFIED[lang_of(language)])
    return ("، " if ar else ", ").join(parts)


def _simulated_note(risks: list[LotRisk], language: str) -> str:
    return " " + labels.SIMULATED_NOTE[lang_of(language)] if any(r.simulated and r.risk is not None for r in risks) else ""


def _blocking_step(risk: LotRisk, path: or_contract.CriticalPathResult | None) -> str | None:
    """The step still blocking the lot: the path's remaining bottleneck, else the lot's current step."""
    return or_contract.blocking_step(risk, path)


# ---- lots_at_risk -------------------------------------------------------------------------------------------
@dataclass
class _Open:
    lot_id: str
    n: int
    risk: LotRisk | None
    step: str | None = None


def _open_lots() -> list[_Open]:
    """Every open lot with its risk (None when it cannot be computed) and blocking step, from one `proc_or` call
    per chunk of at most MAX_LOTS_PER_CALL lots. All chunks share one portfolio and one date."""
    portfolio = contracts.list_tenders()
    tender_of: dict[str, int] = {}
    for lot in portfolio:
        if lot.status in OPEN_STATUSES:
            tender_of.setdefault(lot.id, lot.n)
    ids = sorted(tender_of, key=_lot_sort_key)
    opened: list[_Open] = []
    as_of: date | None = None
    for start in range(0, len(ids), MAX_LOTS_PER_CALL):
        chunk = ids[start:start + MAX_LOTS_PER_CALL]
        answered: dict[str, or_contract.LotRiskStep] = {}
        try:
            batch = or_contract.lot_risks_and_steps(chunk, OR_SETTINGS, lots=portfolio, as_of=as_of)
            answered = {x.lot_id: x for x in batch.lots}
            if as_of is None:
                as_of = batch.run_info.as_of
        except Exception:
            pass                       # the chunk's lots are listed "non calculable"; no retry
        for lot_id in chunk:
            found = answered.get(lot_id)
            if found is not None and found.risk.risk is not None:
                opened.append(_Open(lot_id, tender_of[lot_id], found.risk,
                                    or_contract.blocking_step_of(found)))
            else:
                opened.append(_Open(lot_id, tender_of[lot_id], None))
    return opened


def _is_at_risk(risk: LotRisk) -> bool:
    return risk.risk is not None and (risk.risk >= AT_RISK_THRESHOLD or "expired" in risk.flags)


def _not_listed(k: int, m: int, language: str) -> str:
    if lang_of(language) == "ar":
        return f"غير مدرجة : عدد الأقساط المعرضة للخطر : {k}؛ عدد الأقساط التي تعذّر حساب خطرها : {m}"
    if lang_of(language) == "en":
        return (f"Not listed : {_plural_en(k, 'lot at risk', 'lots at risk')} ; "
                f"{_plural_en(m, 'lot not computable', 'lots not computable')}")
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
        elif lang_of(language) == "en":
            lines.append((n, f"tender {n} : {_plural_en(k, 'lot', 'lots')}, risk cannot be computed : data missing"))
        else:
            lines.append((n, f"AO {n} : {_plural(k, 'lot', 'lots')}, risque non calculable : données manquantes"))
    return lines


def _further_tenders(k: int, language: str) -> str:
    if lang_of(language) == "ar":
        return f"طلبات عروض أخرى فيها أقساط تعذّر حساب خطرها : {k}"
    if lang_of(language) == "en":
        return f"{_plural_en(k, 'other tender has', 'other tenders have')} lots whose risk cannot be computed"
    return f"{_plural(k, 'autre AO a', 'autres AO ont')} des lots dont le risque n'est pas calculable"


def lots_at_risk(language: str) -> BriefingOutput:
    opened = _open_lots()
    uncomputed = [x for x in opened if x.risk is None]
    computed = [x.risk for x in opened if x.risk is not None]
    at_risk = sorted((r for r in computed if _is_at_risk(r)),
                     key=lambda r: (-r.risk, r.days_left if r.days_left is not None else 10 ** 9,
                                    _lot_sort_key(r.lot_id)))
    shown, cut = at_risk[:MAX_LINES], max(0, len(at_risk) - MAX_LINES)
    step_of = {x.lot_id: x.step for x in opened}
    tail = [_risk_line(r, step_of[r.lot_id], language) for r in shown]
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
    elif lang_of(language) == "en":
        summary = (f"{_plural_en(len(at_risk), 'lot at risk', 'lots at risk')} out of {len(opened)} open ; "
                   f"{_plural_en(len(uncomputed), 'lot not computable', 'lots not computable')}.")
        if truncated:
            summary += " The full list is in the watchlist of the dashboard."
    else:
        summary = (f"{_plural(len(at_risk), 'lot à risque', 'lots à risque')} sur {len(opened)} ouverts ; "
                   f"{_plural(len(uncomputed), 'lot non calculable', 'lots non calculables')}.")
        if truncated:
            summary += " La liste complète est dans la liste de surveillance du tableau de bord."
    return _out(summary + _simulated_note(computed, language), lines)


# ---- tender_status ------------------------------------------------------------------------------------------
def _tender_not_found(label: str, language: str) -> str:
    if lang_of(language) == "ar":
        return f"{label} : الصفقة غير موجودة"
    return f"{label} : tender not found" if lang_of(language) == "en" else f"{label} : marché introuvable"


def tender_status(tender: int, language: str) -> BriefingOutput:
    label = lot_label(tender, str(tender), language)
    try:
        result = or_contract.tender_risk(tender, OR_SETTINGS)
    except Exception:
        return _out(_uncomputable(label, language), [])
    if result is None:
        text = _tender_not_found(label, language)
        return _out(text, [])
    path_of = {p.lot_id: p for p in result.critical_paths}
    lines: list[str] = []
    others: list[str] = []
    for risk in sorted(result.lots, key=lambda r: _lot_sort_key(r.lot_id)):
        lot = lot_label(risk.n, risk.lot_id, language)
        if risk.status not in OPEN_STATUSES:
            word = labels.status_label(risk.status, language)
            status_word = {"ar": "الحالة", "en": "status"}.get(lang_of(language), "statut")
            others.append(f"{lot} : {status_word} {word}")
        elif risk.risk is None:
            lines.append(_uncomputable(lot, language))
        else:
            path = path_of.get(risk.lot_id)
            others.append(_risk_line(risk, _blocking_step(risk, path), language,
                                     path.projected_signature if path is not None else None, True))
    count = len(result.lots)
    if lang_of(language) == "ar":
        summary = f"{label} : عدد الأقساط {count}."
    elif lang_of(language) == "en":
        summary = f"{label} : {_plural_en(count, 'lot tracked', 'lots tracked')}."
    else:
        summary = f"{label} : {_plural(count, 'lot suivi', 'lots suivis')}."
    return _out(summary + _simulated_note(result.lots, language), lines + others)


# ---- save proposals -----------------------------------------------------------------------------------------
# a keyed alternative is rendered from `labels.ALTERNATIVE` in the reply language; a keyless one (a hand-built
# result) keeps `proc_or`'s French text, flagged as French in Arabic and replaced by a fixed sentence in English
RECOMMENDATION = {"fr": "Recommandation (à confirmer) : ", "ar": "توصية للتأكيد : ",
                  "en": "Recommendation (to be confirmed): "}
RECOMMENDATION_UNKEYED_AR = "توصية للتأكيد (النص بالفرنسية) : "


def _save_lines(result: or_contract.SaveResult, language: str) -> list[str]:
    lang = lang_of(language)
    lot = lot_label(result.n, result.lot_id, language)
    status = labels.lookup(labels.SAVE_STATUS, result.status, language)
    if result.current_risk is None:
        current = {"ar": "تعذّر حساب الخطر", "en": "risk cannot be computed"}.get(lang, "risque non calculable")
    else:
        current = labels.localise_risk(result.current_display, language)
    head = f"{lot} : {status}"
    head += (f"، الخطر الحالي {current}" if lang == "ar" else
             f", current risk {current}" if lang == "en" else f", risque actuel {current}")
    if result.options:
        option = result.options[0]
        actions = ("؛ " if lang == "ar" else " ; ").join(
            labels.save_action_text(a.lever, a.on, a.days, language) for a in option.actions)
        after = labels.localise_risk(option.risk_display, language)
        head += (f"؛ الإجراءات : {actions}؛ الخطر بعد الإجراءات {after}" if lang == "ar"
                 else f" ; actions : {actions} ; risk with these actions {after}" if lang == "en"
                 else f" ; actions : {actions} ; risque avec ces actions {after}")
    lines = [head]
    keyed = len(result.alternative_keys) == len(result.alternatives)
    for i, text in enumerate(result.alternatives):
        if keyed:
            lines.append(f"{RECOMMENDATION[lang]}{labels.ALTERNATIVE[result.alternative_keys[i]][lang]} ({lot})")
        elif lang == "en":
            lines.append(f"{RECOMMENDATION['en']}{labels.ALTERNATIVE_UNKEYED['en']} ({lot})")
        elif lang == "ar":
            lines.append(f"{RECOMMENDATION_UNKEYED_AR}{text} ({lot})")
        else:
            lines.append(f"{RECOMMENDATION[lang]}{text} ({lot})")
    return lines


def _save_output(results: list[or_contract.SaveResult], language: str, empty: str | None = None) -> BriefingOutput:
    shown, cut = results[:MAX_LINES], max(0, len(results) - MAX_LINES)
    lines = [line for r in shown for line in _save_lines(r, language)]
    if cut:
        lines.append(f"غير مدرجة : {cut} أقساط" if lang_of(language) == "ar"
                     else f"Not listed : {_plural_en(cut, 'lot', 'lots')}" if lang_of(language) == "en"
                     else f"Non listés : {_plural(cut, 'lot', 'lots')}")
    saved = sum(1 for r in results if r.status == "saved")
    if empty is not None and not results:
        return _out(empty, [])
    if lang_of(language) == "ar":
        summary = f"الأقساط المفحوصة : {len(results)}؛ القابلة للإنقاذ : {saved}. الإجراءات مقترحات تُؤكَّد من قبل الإدارة."
    elif lang_of(language) == "en":
        summary = (f"{_plural_en(len(results), 'lot examined', 'lots examined')} ; "
                   f"{_plural_en(saved, 'can be saved', 'can be saved')}. "
                   "Simulated proposals, to be confirmed by the Management.")
    else:
        summary = (f"{_plural(len(results), 'lot examiné', 'lots examinés')} ; "
                   f"{_plural(saved, 'peut être sauvé', 'peuvent être sauvés')}. "
                   "Propositions simulées, à confirmer par la Direction.")
    return _out(summary, lines)


def save_tender_options(tender: int, language: str) -> BriefingOutput:
    results = or_contract.save_tender(tender, AT_RISK_THRESHOLD, OR_SETTINGS)
    label = lot_label(tender, str(tender), language)
    unknown = _tender_not_found(label, language)
    return _save_output(results, language, empty=unknown)


def save_all_options(language: str) -> BriefingOutput:
    return _save_output(or_contract.save_all(AT_RISK_THRESHOLD, OR_SETTINGS), language)


# ---- commission_schedule ------------------------------------------------------------------------------------
def commission_schedule(language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    en = lang_of(language) == "en"
    result = or_contract.schedule(ScheduleRequest(settings=OR_SETTINGS or ORSettings()))
    ordered = sorted(result.assignments, key=lambda a: (not a.expired, a.j120, _lot_sort_key(a.lot_id)))
    shown, cut = ordered[:MAX_LINES], max(0, len(ordered) - MAX_LINES)
    lines = []
    for a in shown:
        parts = [lot_label(a.n, a.lot_id, language) + " : "]
        pieces = []
        if a.needs_commission:
            pieces.append((f"جلسة اللجنة " if ar else "committee on " if en else "commission le ")
                          + _day(a.commission_session, language))
        pieces.append((f"جلسة المجلس " if ar else "board on " if en else "conseil le ")
                      + _day(a.board_session, language))
        pieces.append(("التوقيع المتوقع " if ar else "projected signature on " if en else "signature projetée le ")
                      + _day(a.projected_signature, language))
        pieces.append(_j120_text(a.j120, language))
        if a.expired:
            pieces.append(labels.SAVE_STATUS["expired"][lang_of(language)])
        lines.append(parts[0] + ("، " if ar else ", ").join(pieces))
    if cut:
        lines.append(f"غير مدرجة : {cut} أقساط" if ar else f"Not listed : {_plural_en(cut, 'lot', 'lots')}" if en
                     else f"Non listés : {_plural(cut, 'lot', 'lots')}")
    solver = labels.lookup(labels.SOLVER_STATUS, result.solver_status, language)
    expired = sum(1 for a in result.assignments if a.expired)
    if ar:
        summary = (f"جدول الجلسات المحاكى (الحل : {solver}) : الأقساط {len(result.assignments)}؛ "
                   f"المنتهية صلاحيتها {expired}.")
    elif en:
        summary = (f"Committee calendar (simulated), solver : {solver} ; "
                   f"{_plural_en(len(result.assignments), 'lot to place', 'lots to place')} ; "
                   f"{_plural_en(expired, 'offer expired', 'offers expired')}.")
    else:
        summary = (f"Calendrier des séances (simulé), solveur : {solver} ; "
                   f"{_plural(len(result.assignments), 'lot à placer', 'lots à placer')} ; "
                   f"{_plural(expired, 'offre expirée', 'offres expirées')}.")
    return _out(summary, lines)


# ---- what_if_evaluation -------------------------------------------------------------------------------------
def what_if_evaluation(evaluation_max_days: int, language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    en = lang_of(language) == "en"
    sim = labels.SIMULATED_WORD[lang_of(language)]
    base = OR_SETTINGS or ORSettings()
    result = or_contract.what_if(WhatIfRequest(
        base=base, changes=ORSettingsChanges(evaluation_max_days=evaluation_max_days)))
    saved_ids = set(result.saved_by_risk)
    changed = [d for d in result.lots
               if (d.old_risk, d.old_simulated) != (d.new_risk, d.new_simulated)]
    changed.sort(key=lambda d: (d.lot_id not in saved_ids, d.delta if d.delta is not None else 0.0,
                                _lot_sort_key(d.lot_id)))
    none_text = "تعذّر الحساب" if ar else "not computable" if en else "non calculable"

    def shown(display: str, risk: float | None) -> str:
        return none_text if risk is None else labels.localise_risk(display, language)

    lines = []
    for d in changed[:MAX_LINES]:
        text = (f"{lot_label(d.n, d.lot_id, language)} : "
                f"{'الخطر' if ar else 'risque'} {shown(d.old_display, d.old_risk)} ← {shown(d.new_display, d.new_risk)}"
                if ar else
                f"{lot_label(d.n, d.lot_id, language)} : risk {shown(d.old_display, d.old_risk)} "
                f"→ {shown(d.new_display, d.new_risk)}" if en else
                f"{lot_label(d.n, d.lot_id, language)} : risque {shown(d.old_display, d.old_risk)} "
                f"→ {shown(d.new_display, d.new_risk)}")
        if d.lot_id in saved_ids:
            text += "، خرج من منطقة الخطر" if ar else ", leaves the risk zone" if en else ", sort de la zone de risque"
        lines.append(text)
    cut = max(0, len(changed) - MAX_LINES)
    if cut:
        lines.append(f"غير مدرجة : {cut} أقساط" if ar else f"Not listed : {_plural_en(cut, 'lot', 'lots')}" if en
                     else f"Non listés : {_plural(cut, 'lot', 'lots')}")
    old, new = f"{result.expected_expirations_old:.1f}", f"{result.expected_expirations_new:.1f}"
    if ar:
        summary = (f"السقف المختبر لمدة التقييم : {evaluation_max_days} يوما. الانتهاءات المتوقعة : "
                   f"{old} ({sim}) مقابل {new} ({sim}). الأقساط التي تخرج من منطقة الخطر : {len(saved_ids)} "
                   f"من أصل {len(changed)} تتغير مخاطرها.")
    elif en:
        summary = (f"Evaluation ceiling tested : {_plural_en(evaluation_max_days, 'day', 'days')}. "
                   f"Expected expirations : {old} ({sim}) against {new} ({sim}). "
                   f"{_plural_en(len(saved_ids), 'lot leaves', 'lots leave')} the risk zone "
                   f"out of {_plural_en(len(changed), 'lot whose risk changes', 'lots whose risk changes')}.")
    else:
        summary = (f"Plafond d'évaluation testé : {_plural(evaluation_max_days, 'jour', 'jours')}. "
                   f"Expirations attendues : {old} ({sim}) contre {new} ({sim}). "
                   f"{_plural(len(saved_ids), 'lot sort', 'lots sortent')} de la zone de risque "
                   f"sur {_plural(len(changed), 'lot dont le risque change', 'lots dont le risque change')}.")
    return _out(summary, lines)


# ---- current_alerts -----------------------------------------------------------------------------------------
def _alert_line(alert: contracts.Alert, stored_id: int | None, language: str) -> str:
    ar = lang_of(language) == "ar"
    en = lang_of(language) == "en"
    lang = lang_of(language)
    if alert.days_left >= 0:
        left = (f"متبقي {alert.days_left} يوما" if ar else
                _plural_en(alert.days_left, "day left", "days left") if en
                else _plural(alert.days_left, "jour restant", "jours restants"))
    else:
        left = (f"متأخرة بـ {-alert.days_left} يوما" if ar
                else f"overdue by {_plural_en(-alert.days_left, 'day', 'days')}" if en
                else f"dépassée de {_plural(-alert.days_left, 'jour', 'jours')}")
    kind = labels.RULE_KIND[alert.kind][lang]
    if alert.rule_status == "to_confirm":
        kind += f" ({labels.TO_CONFIRM[lang]})"
    pieces = [labels.lookup(labels.MILESTONE, alert.milestone, language),
              (f"تاريخ الاستحقاق {alert.due.isoformat()}" if ar else
               f"due on {alert.due.isoformat()}" if en else f"échéance le {alert.due.isoformat()}"),
              left,
              (f"المستوى {labels.lookup(labels.ALERT_LEVEL, alert.level, language)}" if ar
               else f"level {labels.lookup(labels.ALERT_LEVEL, alert.level, language)}" if en
               else f"niveau {labels.lookup(labels.ALERT_LEVEL, alert.level, language)}"),
              kind]
    if stored_id is not None:
        pieces.append(f"تنبيه {stored_id}" if ar else f"alert {stored_id}" if en else f"alerte {stored_id}")
    return f"{lot_label(alert.n, alert.lot_id, language)} : " + ("، " if ar else ", ").join(pieces)


def current_alerts(language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    en = lang_of(language) == "en"
    alerts = contracts.list_alerts()
    try:
        stored = {s.alert_key: s.id for s in contracts.list_stored_alerts() if s.id is not None}
    except Exception:
        stored = {}
    shown, cut = alerts[:MAX_LINES], max(0, len(alerts) - MAX_LINES)
    lines = [_alert_line(a, stored.get(f"{a.lot_id}:{a.milestone}"), language) for a in shown]
    if cut:
        lines.append(f"غير مدرجة : {cut} تنبيهات" if ar else
                     f"Not listed : {_plural_en(cut, 'alert', 'alerts')}" if en
                     else f"Non listées : {_plural(cut, 'alerte', 'alertes')}")
    summary = (f"التنبيهات النشطة : {len(alerts)}." if ar
               else f"{_plural_en(len(alerts), 'active alert', 'active alerts')}." if en
               else f"{_plural(len(alerts), 'alerte active', 'alertes actives')}.")
    return _out(summary, lines)


# ---- open_portfolio -----------------------------------------------------------------------------------------
def open_portfolio(language: str) -> BriefingOutput:
    ar = lang_of(language) == "ar"
    en = lang_of(language) == "en"
    open_lots = [t for t in contracts.list_tenders() if t.status in OPEN_STATUSES]
    per_status = [(s, sum(1 for t in open_lots if t.status == s)) for s in OPEN_STATUSES]
    parts = [f"{labels.status_label(s, language)} {k}" if ar else f"{k} {labels.status_label(s, language)}"
             for s, k in per_status if k]
    if ar:
        summary = f"الأقساط المفتوحة : {len(open_lots)}" + (" (" + "، ".join(parts) + ")" if parts else "") + "."
    elif en:
        summary = (f"{_plural_en(len(open_lots), 'open lot', 'open lots')}"
                   + (" (" + " ; ".join(parts) + ")" if parts else "") + ".")
    else:
        summary = (f"{_plural(len(open_lots), 'lot ouvert', 'lots ouverts')}"
                   + (" (" + " ; ".join(parts) + ")" if parts else "") + ".")
    return _out(summary, [])


# ---- execution_status (#159) --------------------------------------------------------------------------------
class ExecutionInput(BaseModel):
    """Every field comes from the context: code read the figures in the question; the model binds nothing."""
    language: str
    exec_progress: str
    exec_time: str
    exec_financial: str
    exec_ref: str


_EXEC_TEXT = {
    "ask_figures": {
        "fr": "Pour analyser l'exécution, indiquez l'avancement réalisé et la part du délai écoulée : quels sont-ils ? "
              "Par exemple « réalisé à 40 %, 65 % du délai », ou un marché d'exemple (S-01 à S-06).",
        "ar": "لتحليل التنفيذ، اذكروا نسبة الإنجاز والجزء المنقضي من الأجل : ما هما ؟ مثلا « منجزة بنسبة 40 % و65 % "
              "من الأجل »، أو صفقة نموذجية (S-01 إلى S-06).",
        "en": "To analyse the execution, give the progress achieved and the share of the time elapsed: what are they? "
              "For example \"done at 40 %, 65 % of the time\", or a sample contract (S-01 to S-06).",
    },
    "unknown_ref": {
        "fr": "Ce marché d'exemple n'existe pas : lequel voulez-vous analyser (S-01 à S-06) ?",
        "ar": "هذه الصفقة النموذجية غير موجودة : أيها تريدون تحليلها (S-01 إلى S-06) ؟",
        "en": "That sample contract does not exist: which one do you want to analyse (S-01 to S-06)?",
    },
    "out_of_range": {
        "fr": "Chaque pourcentage doit être compris entre 0 et 100. Quel est l'avancement réel, et quelle part du "
              "délai est écoulée ?",
        "ar": "يجب أن تكون كل نسبة بين 0 و100. ما هي نسبة الإنجاز الفعلية، وما الجزء المنقضي من الأجل ؟",
        "en": "Each percentage must be between 0 and 100. What is the actual progress, and what share of the time "
              "has elapsed?",
    },
    "dates_win": {
        "fr": "Le délai consommé vient des dates du marché d'exemple ; le pourcentage de délai de la question n'est pas utilisé.",
        "ar": "المدة المستهلكة محسوبة من تواريخ الصفقة النموذجية ؛ ولا تُعتمد نسبة الأجل الواردة في السؤال.",
        "en": "The time consumed comes from the dates of the sample contract; the time percentage in the question "
              "is not used.",
    },
}
_EXEC_STATUS = {
    "on_track": {"fr": "dans les temps", "ar": "في الآجال", "en": "on track"},
    "watch": {"fr": "à surveiller", "ar": "تحت المراقبة", "en": "to watch"},
    "significant_delay": {"fr": "retard significatif", "ar": "تأخير ملحوظ", "en": "significant delay"},
    "critical": {"fr": "critique", "ar": "حرج", "en": "critical"},
}
_EXEC_RECO_AR = {
    "follow_up": "مواصلة متابعة الإنجاز عند كل كشف أشغال.",
    "site_meeting": "عقد اجتماع ميداني مع صاحب الصفقة لفهم الفارق.",
    "check_suspensions": "التثبت في الملف من أوامر التوقف والاستئناف: وحدها التوقفات المصادق عليها تمدد الأجل.",
    "recovery_schedule": "مطالبة صاحب الصفقة بجدول تدارك مؤرخ.",
    "formal_notice": "إعداد مشروع إنذار، يصادق عليه شخص قبل أي إرسال.",
    "check_payments": "التثبت من الكشوفات قبل الدفع القادم: المدفوع يفوق الإنجاز الفعلي.",
    "record_delivery": "معاينة الاستلام وتسجيل تاريخ التسليم.",
    "penalty_letter": "إعداد مراسلة غرامات التأخير (مشروع للمصادقة) عن التأخير المعاين.",
    "close_out": "سُلّمت الخدمة في الآجال: إغلاق متابعة التنفيذ.",
}
_EXEC_RECO_EN = {
    "follow_up": "Keep following the progress at each work statement.",
    "site_meeting": "Hold a site meeting with the contract owner to understand the gap.",
    "check_suspensions": "Check the file for stop and restart orders: only approved suspensions extend the time.",
    "recovery_schedule": "Ask the contract owner for a dated recovery schedule.",
    "formal_notice": "Prepare a draft formal notice, to be approved by a person before anything is sent.",
    "check_payments": "Check the statements before the next payment: the amount paid exceeds the actual progress.",
    "record_delivery": "Record the acceptance and the delivery date.",
    "penalty_letter": "Prepare the late-penalty letter (a draft to approve) for the recorded delay.",
    "close_out": "The service was delivered on time: close the execution follow-up.",
}


def _dec(text: str) -> Decimal | None:
    return Decimal(text) if text else None


def _num(value: Decimal, language: str) -> str:
    """« 25.0 » -> « 25 », « 0.62 » -> « 0,62 » (French) or « 0.62 » (Arabic): the API already rounded."""
    text = format(value.normalize(), "f") if value == value.to_integral() else format(value, "f").rstrip("0")
    return text if lang_of(language) in ("ar", "en") else text.replace(".", ",")


def _exec_lines(a, language: str) -> tuple[str, list[str]]:
    ar = lang_of(language) == "ar"
    if lang_of(language) == "en":
        return _exec_lines_en(a, language)
    pct = lambda v: f"{_num(v, language)} %"  # noqa: E731
    sim = labels.SIMULATED_WORD[lang_of(language)]
    status = _EXEC_STATUS[a.status][lang_of(language)]
    index = "—" if a.progress_index is None else _num(a.progress_index, language)
    if ar:
        head = (f"تحليل التنفيذ ({sim}، الصفقة النموذجية {a.contract_ref})" if a.contract_ref else "تحليل التنفيذ")
        summary = (f"{head} : الإنجاز {pct(a.physical_progress)}، المدة المستهلكة {pct(a.time_consumed)}، "
                   f"الفارق {_num(a.gap_points, language)} نقطة، مؤشر الإنجاز {index}. "
                   f"الوضعية (عتبة داخلية تخضع لمصادقة الوكالة) : {status}.")
    else:
        head = (f"Analyse d'exécution ({sim}, marché d'exemple {a.contract_ref})" if a.contract_ref
                else "Analyse d'exécution")
        summary = (f"{head} : avancement {pct(a.physical_progress)}, délai consommé {pct(a.time_consumed)}, "
                   f"écart {_num(a.gap_points, language)} points, indice d'avancement {index}. "
                   f"Statut (seuil interne, à valider par l'AFI) : {status}.")
    lines: list[str] = []
    if a.projected_total_pct is not None:
        lines.append(f"المدة الجملية المتوقعة : {pct(a.projected_total_pct)} من الأجل التعاقدي "
                     f"(+{pct(a.projected_overrun_pct)})" if ar else
                     f"Durée totale projetée : {pct(a.projected_total_pct)} du délai contractuel "
                     f"(+{pct(a.projected_overrun_pct)})")
    if a.projected_delay_days is not None:
        lines.append(f"التأخير المتوقع : {a.projected_delay_days} يوما" if ar
                     else f"Retard projeté : {_plural(a.projected_delay_days, 'jour', 'jours')}")
    if a.contractual_end is not None:
        lines.append(f"نهاية الأجل التعاقدي : {_day(a.contractual_end, language)}" if ar
                     else f"Fin contractuelle : {_day(a.contractual_end, language)}")
    if a.contractual_late:
        days = a.days_past_end or 0
        lines.append(f"تجاوز الأجل التعاقدي بـ {days} يوما" if ar
                     else f"Délai contractuel dépassé de {_plural(days, 'jour', 'jours')}")
    if a.financial_progress is not None:
        lines.append(f"المبلغ المدفوع : {pct(a.financial_progress)}" if ar
                     else f"Montant payé : {pct(a.financial_progress)}")
    e = a.exposure
    if e.penalty is not None:
        amount = f"{e.penalty:,.3f}".replace(",", " ")
        lines.append(f"الغرامة عن التأخير المتوقع : {amount} دينار" + (" (في حدود 5 %)" if e.capped else "") if ar
                     else f"Pénalité pour le retard projeté : {amount.replace('.', ',')} TND"
                     + (" (plafonnée à 5 %)" if e.capped else ""))
    else:
        lines.append("الغرامة : في حدود 5 % من المبلغ، لا يمكن احتساب المبلغ" if ar else e.message)
    for r in a.recommendations[: max(0, MAX_LINES - len(lines))]:
        lines.append(f"توصية : {_EXEC_RECO_AR[r.code]}" if ar else f"Recommandation : {r.text}")
    return summary, lines


def _exec_lines_en(a, language: str) -> tuple[str, list[str]]:
    pct = lambda v: f"{_num(v, language)} %"  # noqa: E731
    sim = labels.SIMULATED_WORD["en"]
    index = "—" if a.progress_index is None else _num(a.progress_index, language)
    head = f"Execution analysis ({sim}, sample contract {a.contract_ref})" if a.contract_ref else "Execution analysis"
    summary = (f"{head}: progress {pct(a.physical_progress)}, time consumed {pct(a.time_consumed)}, "
               f"gap {_num(a.gap_points, language)} points, progress index {index}. "
               f"Status (internal threshold, to be approved by AFI): {_EXEC_STATUS[a.status]['en']}.")
    lines: list[str] = []
    if a.projected_total_pct is not None:
        lines.append(f"Projected total duration: {pct(a.projected_total_pct)} of the contractual time "
                     f"(+{pct(a.projected_overrun_pct)})")
    if a.projected_delay_days is not None:
        lines.append(f"Projected delay: {_plural_en(a.projected_delay_days, 'day', 'days')}")
    if a.contractual_end is not None:
        lines.append(f"Contractual end: {_day(a.contractual_end, language)}")
    if a.contractual_late:
        lines.append(f"Contractual time exceeded by {_plural_en(a.days_past_end or 0, 'day', 'days')}")
    if a.financial_progress is not None:
        lines.append(f"Amount paid: {pct(a.financial_progress)}")
    e = a.exposure
    if e.penalty is not None:
        amount = f"{e.penalty:,.3f}".replace(",", " ")
        lines.append(f"Penalty for the projected delay: {amount} TND" + (" (capped at 5 %)" if e.capped else ""))
    else:
        lines.append("Penalty: capped at 5 % of the amount, the amount cannot be computed")
    for r in a.recommendations[: max(0, MAX_LINES - len(lines))]:
        lines.append(f"Recommendation: {_EXEC_RECO_EN[r.code]}")
    return summary, lines


def execution_status(language: str, exec_progress: str, exec_time: str, exec_financial: str,
                     exec_ref: str) -> BriefingOutput:
    """Progress versus time consumed (#159), computed by proc_execution; the figures came from the question."""
    from modules.proc_execution import contract as execution
    lang = lang_of(language)
    progress, time, financial = _dec(exec_progress), _dec(exec_time), _dec(exec_financial)
    notes: list[str] = []
    try:
        if exec_ref:
            a = execution.analyse_contract(exec_ref)
            if time is not None:
                notes.append(_EXEC_TEXT["dates_win"][lang])
        elif progress is not None and time is not None:
            a = execution.analyse(execution.AnalysisInput(physical_progress=progress, time_consumed=time,
                                                          financial_progress=financial))
        else:
            return _out(_EXEC_TEXT["ask_figures"][lang], [])
    except execution.ContractNotFound:
        return _out(_EXEC_TEXT["unknown_ref"][lang], [])
    except execution.AnalysisRejected:
        return _out(_EXEC_TEXT["out_of_range"][lang], [])
    summary, lines = _exec_lines(a, language)
    return _out(summary, (notes + lines)[:MAX_LINES])


# ---- tender file check: missing pieces and clauses (art. 29 and 30, #59) ----------------

class TenderFileInput(BaseModel):
    tender: int = Field(ge=1)
    language: str


_FILE_SUMMARY: dict[str, dict[str, str]] = {
    "ok":        {"fr": "Dossier vérifié : toutes les pièces et clauses sont présentes.",
                  "ar": "الملف مفحوص : جميع الوثائق والبنود موجودة.",
                  "en": "File checked: all pieces and clauses are present."},
    "missing":   {"fr": "{n} pièce(s)/clause(s) manquante(s) sur {total} requises pour ce marché.",
                  "ar": "{n} وثيقة/بند ناقص(ة) من أصل {total} مطلوبة لهذه الصفقة.",
                  "en": "{n} missing piece(s)/clause(s) out of {total} required for this tender."},
    "unchecked": {"fr": "{n} pièce(s)/clause(s) non encore vérifiée(s) sur {total} requises.",
                  "ar": "{n} وثيقة/بند لم يُفحص(ا) بعد من أصل {total} مطلوبة.",
                  "en": "{n} piece(s)/clause(s) not yet checked out of {total} required."},
    "empty":     {"fr": "Aucune pièce ou clause enregistrée dans le catalogue pour ce type de marché.",
                  "ar": "لا توجد وثائق أو بنود مسجلة ��ي الفهرس لهذا النوع من الصفقات.",
                  "en": "No pieces or clauses registered in the catalogue for this tender type."},
    "not_found": {"fr": "Le marché {n} est introuvable.",
                  "ar": "الصفقة {n} غير موجودة.",
                  "en": "Tender {n} not found."},
}

_FILE_ITEM_PREFIX: dict[str, dict[str, str]] = {
    "missing":   {"fr": "MANQUANT", "ar": "ناقص", "en": "MISSING"},
    "present":   {"fr": "présent",  "ar": "موجود", "en": "present"},
    "unchecked": {"fr": "non vérifié", "ar": "غير مفحوص", "en": "not checked"},
}


def tender_file_check(tender: int, language: str) -> BriefingOutput:
    """List the AO file pieces (art. 29) and clauses (art. 30) that are missing or not yet checked.
    The check is NEVER declared complete by this tool: only a person may validate completeness."""
    lang = lang_of(language)
    try:
        report = contracts.tender_file_report(tender, language)
    except Exception:
        summary = _FILE_SUMMARY["not_found"][lang].format(n=tender)
        return _out(summary, [])

    total = len(report.items)
    if total == 0:
        return _out(_FILE_SUMMARY["empty"][lang], [])

    n_missing = len(report.missing)
    n_unchecked = len(report.unchecked)

    if n_missing > 0:
        summary = _FILE_SUMMARY["missing"][lang].format(n=n_missing, total=total)
    elif n_unchecked > 0:
        summary = _FILE_SUMMARY["unchecked"][lang].format(n=n_unchecked, total=total)
    else:
        summary = _FILE_SUMMARY["ok"][lang]

    lines: list[str] = []
    for item in report.items:
        if item.present is None:
            prefix = _FILE_ITEM_PREFIX["unchecked"][lang]
        elif not item.present:
            prefix = _FILE_ITEM_PREFIX["missing"][lang]
        else:
            prefix = _FILE_ITEM_PREFIX["present"][lang]
        article_ref = f"art. {item.article}"
        line = f"{item.label} ({article_ref}) : {prefix}"
        if item.note:
            line += f" — {item.note}"
        lines.append(line)

    return _out(summary, lines[:FACT_BUDGET])
