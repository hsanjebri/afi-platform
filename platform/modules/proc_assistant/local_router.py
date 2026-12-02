"""Choosing the briefing tool by code when no local model can route the question.

Without a model the briefing used to answer every question with the at-risk list, so « où en est le
marché 12 ? » got the same reply as « quels marchés sont critiques ? ». This router reads the topic, or
the question's tender number and keywords (French, Arabic, Tunisian Arabic, English), and calls the
matching tool. It only chooses the tool: every figure still comes from the tool, nothing is generated.
"""
import re
import unicodedata
from collections.abc import Callable

from modules.proc_assistant import tools
from modules.proc_assistant.labels import lang_of
from modules.proc_assistant.tools import BriefingLine, BriefingOutput

HEADER = {
    "fr": "Pas de modèle local disponible ; réponse établie par le code à partir des données des marchés.",
    "ar": "لا يوجد نموذج محلي متاح ؛ أعد النظام هذه الإجابة آليا انطلاقا من معطيات الصفقات.",
    "en": "No local model is available; this answer was established by the code from the tender data.",
}

# Topics a suggestion button sends; "tender"/"save_tender" need a number and go through the question.
_TOPIC_ROUTES = {"at_risk": "at_risk", "alerts": "alerts", "save_all": "save_all", "portfolio": "portfolio",
                 "schedule": "schedule"}

_TENDER = re.compile(
    r"(?:march[eé]s?|ao|appel d.offres?|tender|صفقة|الصفقة|طلب العروض|عدد)\s*(?:n\s?[°o]\.?\s*|رقم\s*)?(\d{1,4})\b")
_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("execution", ("pénalit", "penalit", "délai contractuel", "delai contractuel", "exécution", "execution",
                   "contrats", "غرامات", "غرامة", "التنفيذ", "penalt")),
    ("save", ("sauver", "sauvetage", "leviers", "save", "rescue", "انقاذ", "إنقاذ", "ننقذ")),
    ("alerts", ("alerte", "relance", "intervention", "alert", "تنبيه", "تنبيهات", "تذكير")),
    ("schedule", ("seance", "séance", "commission", "calendrier", "schedule", "جلسة", "جلسات", "لجنة")),
    ("portfolio", ("portefeuille", "statut", "ouverts", "en cours", "portfolio", "محفظة", "وضعية")),
]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def route(question: str | None, topic: str | None) -> tuple[str, int | None]:
    """The route name and, for a tender route, the tender number. Unknown questions go to the at-risk list."""
    if topic in _TOPIC_ROUTES and not (question or "").strip():
        return _TOPIC_ROUTES[topic], None
    text = _fold(question or "")
    found = _TENDER.search(text)
    wants = next((name for name, words in _WORDS if any(w in text for w in words)), None)
    if found:
        return ("save_tender" if wants == "save" else "tender"), int(found.group(1))
    if wants == "save":
        return "save_all", None
    if wants is not None:
        return wants, None
    return "at_risk", None


def answer(question: str | None, topic: str | None, language: str) -> tuple[str, BriefingOutput]:
    """The route taken and the tool output for it."""
    name, number = route(question, topic)
    calls: dict[str, Callable[[], BriefingOutput]] = {
        "at_risk": lambda: tools.lots_at_risk(language=language),
        "alerts": lambda: tools.current_alerts(language=language),
        "save_all": lambda: tools.save_all_options(language=language),
        "portfolio": lambda: tools.open_portfolio(language=language),
        "schedule": lambda: tools.commission_schedule(language=language),
        "tender": lambda: tools.tender_status(number, language=language),
        "save_tender": lambda: tools.save_tender_options(number, language=language),
        "execution": lambda: execution_penalties(language),
    }
    return name, calls[name]()


def render(output: BriefingOutput, language: str) -> str:
    parts = [HEADER[lang_of(language)], output.summary]
    parts.extend(f"• {item.line}" for item in output.items)
    return "\n".join(parts)


def _tnd(value) -> str:
    whole, _, frac = f"{value:.3f}".partition(".")
    return f"{int(whole):,}".replace(",", " ") + "," + frac + " TND"


def execution_penalties(language: str) -> BriefingOutput:
    """Late contracts and their capped penalties, as proc_execution computes them on its sample contracts."""
    from modules.proc_execution import contract as execution

    ar = lang_of(language) == "ar"
    exposure = execution.exposure()
    lines = [line for line in execution.penalty_lines() if line.days_late > 0]
    if ar:
        summary = (f"غرامات التأخير الجارية (محاكاة): {_tnd(exposure.total)} على {exposure.contracts} صفقات متابعة، "
                   f"{exposure.late_contracts} متأخرة، {exposure.capped_contracts} بلغت سقف 5 %.")
    else:
        summary = (f"Pénalités en cours (simulé) : {_tnd(exposure.total)} sur {exposure.contracts} marchés suivis, "
                   f"{exposure.late_contracts} en retard, {exposure.capped_contracts} plafonnée(s) à 5 %.")
    items = []
    for line in lines:
        capped = (" (سقف 5 %)" if ar else " (plafonnée à 5 %)") if line.capped else ""
        text = (f"{line.contract.ref} : {line.days_late} يوم تأخير، غرامة {_tnd(line.penalty)}{capped}" if ar else
                f"{line.contract.ref} : {line.days_late} jours de retard, pénalité {_tnd(line.penalty)}{capped}")
        items.append(BriefingLine(line=text))
    return BriefingOutput(summary=summary, items=items)
