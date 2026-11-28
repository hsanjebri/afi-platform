"""Labels of the briefing: French and Arabic words for every status, step, milestone, level, rule kind,
save status, lever and solver status the tools name. Words only: every number and date is added by code
at the call site. Tunisian replies use the Arabic labels (written in Arabic script)."""
from typing import Literal, get_args

from kernel.results import OBSERVED, SIMULATED
from modules.proc_contracts.contract import STEPS, TenderStatus
from modules.proc_or.contract import Lever, SaveStatus

Lang = Literal["fr", "ar"]
LANGUAGES: tuple[str, ...] = ("fr", "ar")

# the only words of the risk label that proc_or writes
SIMULATED_AR = "محاكاة"
OBSERVED_AR = "مثبت"


def lang_of(language: str) -> Lang:
    """`aeb` (Tunisian, Arabic script) and `ar` use the Arabic labels; anything else is French."""
    return "ar" if language in ("ar", "aeb") else "fr"


STATUS: dict[str, dict[str, str]] = {
    "not_launched": {"fr": "non lancé", "ar": "غير مطلق"},
    "published": {"fr": "publié", "ar": "منشور"},
    "opened": {"fr": "offres ouvertes", "ar": "تم فتح العروض"},
    "under_evaluation": {"fr": "en évaluation", "ar": "قيد التقييم"},
    "evaluated": {"fr": "évalué", "ar": "تم التقييم"},
    "at_commission": {"fr": "à la commission", "ar": "لدى اللجنة"},
    "approved_waiting_signature": {"fr": "approuvé, en attente de signature", "ar": "تمت الموافقة، في انتظار التوقيع"},
    "signed": {"fr": "signé", "ar": "موقّع"},
    "unsuccessful": {"fr": "infructueux", "ar": "غير مجد"},
}

# step ids as proc_or names them (the date fields of a lot); `commission_file_complete` is a recorded date
STEP: dict[str, dict[str, str]] = {
    "tuneps_insertion": {"fr": "insertion sur TUNEPS", "ar": "النشر على تونيبس"},
    "opening": {"fr": "ouverture des offres", "ar": "فتح العروض"},
    "sent_for_evaluation": {"fr": "envoi pour évaluation", "ar": "الإحالة على التقييم"},
    "evaluation_report": {"fr": "évaluation des offres", "ar": "تقييم العروض"},
    "commission_submission": {"fr": "passage en commission", "ar": "العرض على اللجنة"},
    "commission_file_complete": {"fr": "dossier complet reçu par la commission", "ar": "استلام اللجنة للملف كاملا"},
    "board_date": {"fr": "conseil d'administration", "ar": "مجلس الإدارة"},
    "signature_date": {"fr": "signature", "ar": "التوقيع"},
}
STEP_UNDETERMINED = {"fr": "étape non déterminée", "ar": "مرحلة غير محددة"}

MILESTONE: dict[str, dict[str, str]] = {
    "j60": {"fr": "J60", "ar": "اليوم 60"},
    "j120_minus_45": {"fr": "J120 moins 45 jours", "ar": "اليوم 120 ناقص 45 يوما"},
    "j90": {"fr": "J90", "ar": "اليوم 90"},
    "j120": {"fr": "J120", "ar": "اليوم 120"},
    "control_commission_opinion": {"fr": "avis de la commission de contrôle", "ar": "رأي لجنة الرقابة"},
}

ALERT_LEVEL: dict[str, dict[str, str]] = {
    "reminder": {"fr": "rappel", "ar": "تذكير"},
    "due": {"fr": "échéance", "ar": "استحقاق"},
    "overdue": {"fr": "retard", "ar": "تأخر"},
    "escalation": {"fr": "escalade", "ar": "تصعيد"},
}

RULE_KIND: dict[str, dict[str, str]] = {
    "legal": {"fr": "règle légale", "ar": "قاعدة قانونية"},
    "contractual": {"fr": "règle contractuelle", "ar": "قاعدة تعاقدية"},
    "internal": {"fr": "règle interne", "ar": "قاعدة داخلية"},
    "recommendation": {"fr": "recommandation", "ar": "توصية"},
}
TO_CONFIRM = {"fr": "à confirmer", "ar": "للتأكيد"}

SAVE_STATUS: dict[str, dict[str, str]] = {
    "already_safe": {"fr": "déjà sous le seuil", "ar": "تحت العتبة أصلا"},
    "saved": {"fr": "peut être sauvé", "ar": "يمكن إنقاذه"},
    "cannot_save": {"fr": "ne peut pas être sauvé par ces leviers", "ar": "لا يمكن إنقاذه بهذه الإجراءات"},
    "expired": {"fr": "offres expirées", "ar": "انتهت صلاحية العروض"},
    "not_open": {"fr": "non ouvert", "ar": "غير مفتوح"},
    "missing_dates": {"fr": "dates manquantes", "ar": "تواريخ ناقصة"},
}

# sentence templates: `{date}` (ISO) or `{days}` is filled by code from the SaveAction, never from its description
LEVER: dict[str, dict[str, str]] = {
    "sign_within": {"fr": "signer au plus tard {days} jours après le conseil",
                    "ar": "التوقيع في أجل أقصاه {days} يوما بعد مجلس الإدارة"},
    "report_by": {"fr": "rapport d'évaluation au plus tard le {date}",
                  "ar": "تقرير التقييم في أجل أقصاه {date}"},
    "commission_session": {"fr": "séance de commission le {date}",
                           "ar": "جلسة اللجنة بتاريخ {date}"},
    "board_session": {"fr": "séance du conseil le {date}",
                      "ar": "جلسة مجلس الإدارة بتاريخ {date}"},
}
LEVER_NAME: dict[str, dict[str, str]] = {
    "sign_within": {"fr": "signature après le conseil", "ar": "التوقيع بعد مجلس الإدارة"},
    "report_by": {"fr": "rapport d'évaluation", "ar": "تقرير التقييم"},
    "commission_session": {"fr": "séance de commission", "ar": "جلسة اللجنة"},
    "board_session": {"fr": "séance du conseil", "ar": "جلسة مجلس الإدارة"},
}
LEVER_SLOT = {"sign_within": "days", "report_by": "date", "commission_session": "date", "board_session": "date"}
DATE_UNSPECIFIED = {"fr": "date non précisée", "ar": "التاريخ غير محدد"}

SOLVER_STATUS: dict[str, dict[str, str]] = {
    "OPTIMAL": {"fr": "optimal", "ar": "أمثل"},
    "FEASIBLE": {"fr": "réalisable", "ar": "ممكن"},
    "INFEASIBLE": {"fr": "infaisable", "ar": "غير ممكن"},
    "MODEL_INVALID": {"fr": "modèle invalide", "ar": "نموذج غير صالح"},
    "UNKNOWN": {"fr": "inconnu", "ar": "غير معروف"},
}

SIMULATED_NOTE = {
    "fr": "Risques simulés, ce ne sont pas des mesures.",
    "ar": "المخاطر محاكاة وليست قياسات.",
}
SIMULATED_WORD = {"fr": SIMULATED, "ar": SIMULATED_AR}


def lookup(table: dict[str, dict[str, str]], key: str, language: str) -> str:
    """The label of `key`; an unknown key renders as itself with `_` replaced by spaces."""
    entry = table.get(key)
    return entry[lang_of(language)] if entry else key.replace("_", " ")


def status_label(status: str, language: str) -> str:
    return lookup(STATUS, status, language)


def step_label(step: str | None, language: str) -> str:
    if not step:
        return STEP_UNDETERMINED[lang_of(language)]
    return lookup(STEP, step, language)


def localise_risk(display: str, language: str) -> str:
    """Replace the trailing `(simulé)` / `(constaté)` of a risk display by its Arabic word for `ar`."""
    if lang_of(language) == "fr":
        return display
    for fr_word, ar_word in ((SIMULATED, SIMULATED_AR), (OBSERVED, OBSERVED_AR)):
        suffix = f"({fr_word})"
        if display.endswith(suffix):
            return display[: -len(suffix)] + f"({ar_word})"
    return display


def lot_label(n: int, lot_id: str, language: str) -> str:
    """`AO <n>` plus `, lot <k>` for a lot of a multi-lot tender (id `<n>.<k>`)."""
    index = lot_id.split(".", 1)[1] if "." in lot_id else None
    if lang_of(language) == "ar":
        return f"طلب العروض {n}" + (f"، القسط {index}" if index else "")
    return f"AO {n}" + (f", lot {index}" if index else "")


def save_action_text(lever: str, on: object, days: int | None, language: str) -> str:
    """One action as a sentence built from the lever and its value: the date (ISO) or the number of days."""
    lang = lang_of(language)
    template = LEVER[lever][lang]
    value = days if LEVER_SLOT[lever] == "days" else (on.isoformat() if on is not None else None)
    if value is None:
        return f"{LEVER_NAME[lever][lang]} : {DATE_UNSPECIFIED[lang]}"
    return template.format(**{LEVER_SLOT[lever]: value})


def covered_literals() -> dict[str, tuple[str, ...]]:
    """The source literals the label tables must cover (checked by a test)."""
    return {"status": get_args(TenderStatus), "lever": get_args(Lever), "save_status": get_args(SaveStatus),
            "step": (*STEPS, "commission_file_complete")}
