"""Labels of the briefing: French, Arabic and English words for every status, step, milestone, level, rule kind,
save status, lever and solver status the tools name. Words only: every number and date is added by code
at the call site. Tunisian replies use the Arabic labels (written in Arabic script)."""
from typing import Literal, get_args

from kernel.results import OBSERVED, SIMULATED
from modules.proc_contracts.contract import STEPS, TenderStatus
from modules.proc_or.contract import Lever, SaveStatus

Lang = Literal["fr", "ar", "en"]
LANGUAGES: tuple[str, ...] = ("fr", "ar", "en")

# the only words of the risk label that proc_or writes
SIMULATED_AR = "محاكاة"
OBSERVED_AR = "مثبت"
SIMULATED_EN = "simulated"
OBSERVED_EN = "observed"


def lang_of(language: str) -> Lang:
    """`aeb` (Tunisian, Arabic script) and `ar` use the Arabic labels, `en` the English ones; anything else is French."""
    if language in ("ar", "aeb"):
        return "ar"
    return "en" if language == "en" else "fr"


STATUS: dict[str, dict[str, str]] = {
    "not_launched": {"fr": "non lancé", "ar": "غير مطلق", "en": "not launched"},
    "published": {"fr": "publié", "ar": "منشور", "en": "published"},
    "opened": {"fr": "offres ouvertes", "ar": "تم فتح العروض", "en": "offers opened"},
    "under_evaluation": {"fr": "en évaluation", "ar": "قيد التقييم", "en": "under evaluation"},
    "evaluated": {"fr": "évalué", "ar": "تم التقييم", "en": "evaluated"},
    "at_commission": {"fr": "à la commission", "ar": "لدى اللجنة", "en": "at the committee"},
    "approved_waiting_signature": {"fr": "approuvé, en attente de signature", "ar": "تمت الموافقة، في انتظار التوقيع", "en": "approved, awaiting signature"},
    "signed": {"fr": "signé", "ar": "موقّع", "en": "signed"},
    "unsuccessful": {"fr": "infructueux", "ar": "غير مجد", "en": "unsuccessful"},
}

# step ids as proc_or names them (the date fields of a lot); `commission_file_complete` is a recorded date
STEP: dict[str, dict[str, str]] = {
    "tuneps_insertion": {"fr": "insertion sur TUNEPS", "ar": "النشر على تونيبس", "en": "TUNEPS insertion"},
    "opening": {"fr": "ouverture des offres", "ar": "فتح العروض", "en": "opening of offers"},
    "sent_for_evaluation": {"fr": "envoi pour évaluation", "ar": "الإحالة على التقييم", "en": "sent for evaluation"},
    "evaluation_report": {"fr": "évaluation des offres", "ar": "تقييم العروض", "en": "evaluation of offers"},
    "commission_submission": {"fr": "passage en commission", "ar": "العرض على اللجنة", "en": "submission to the committee"},
    "commission_file_complete": {"fr": "dossier complet reçu par la commission", "ar": "استلام اللجنة للملف كاملا", "en": "complete file received by the committee"},
    "board_date": {"fr": "conseil d'administration", "ar": "مجلس الإدارة", "en": "board of directors"},
    "signature_date": {"fr": "signature", "ar": "التوقيع", "en": "signature"},
}
STEP_UNDETERMINED = {"fr": "étape non déterminée", "ar": "مرحلة غير محددة", "en": "step not determined"}

MILESTONE: dict[str, dict[str, str]] = {
    "j60": {"fr": "J60", "ar": "اليوم 60", "en": "J60"},
    "j120_minus_45": {"fr": "J120 moins 45 jours", "ar": "اليوم 120 ناقص 45 يوما", "en": "J120 minus 45 days"},
    "j90": {"fr": "J90", "ar": "اليوم 90", "en": "J90"},
    "j120": {"fr": "J120", "ar": "اليوم 120", "en": "J120"},
    "control_commission_opinion": {"fr": "avis de la commission de contrôle", "ar": "رأي لجنة الرقابة", "en": "opinion of the control committee"},
    "works_statement_acceptance": {"fr": "acceptation du décompte provisoire (art. 101)", "ar": "قبول الكشف الوقتي (الفصل 101)", "en": "acceptance of the interim statement (art. 101)"},
    "supplies_services_acceptance": {"fr": "réception des fournitures ou services livrés (art. 101)", "ar": "استلام المواد أو الخدمات المسلّمة (الفصل 101)", "en": "acceptance of delivered supplies or services (art. 101)"},
    "payment_refusal_notice": {"fr": "notification d'un refus de paiement (art. 102)", "ar": "الإعلام برفض الخلاص (الفصل 102)", "en": "notice of a payment refusal (art. 102)"},
    "payment_order": {"fr": "ordonnancement du paiement (art. 103)", "ar": "الإذن بالدفع (الفصل 103)", "en": "payment order (art. 103)"},
    "payment_by_accountant": {"fr": "paiement par le comptable public (art. 103)", "ar": "الخلاص من قبل المحاسب العمومي (الفصل 103)", "en": "payment by the public accountant (art. 103)"},
    "final_settlement_submission": {"fr": "établissement du décompte définitif (art. 104)", "ar": "إعداد الكشف النهائي (الفصل 104)", "en": "drawing up the final settlement (art. 104)"},
    "final_settlement_review": {"fr": "examen du décompte définitif par la commission (art. 104)", "ar": "دراسة الكشف النهائي من قبل اللجنة (الفصل 104)", "en": "review of the final settlement by the commission (art. 104)"},
}

ALERT_LEVEL: dict[str, dict[str, str]] = {
    "reminder": {"fr": "rappel", "ar": "تذكير", "en": "reminder"},
    "due": {"fr": "échéance", "ar": "استحقاق", "en": "due"},
    "overdue": {"fr": "retard", "ar": "تأخر", "en": "overdue"},
    "escalation": {"fr": "escalade", "ar": "تصعيد", "en": "escalation"},
}

RULE_KIND: dict[str, dict[str, str]] = {
    "legal": {"fr": "règle légale", "ar": "قاعدة قانونية", "en": "legal rule"},
    "contractual": {"fr": "règle contractuelle", "ar": "قاعدة تعاقدية", "en": "contractual rule"},
    "internal": {"fr": "règle interne", "ar": "قاعدة داخلية", "en": "internal rule"},
    "recommendation": {"fr": "recommandation", "ar": "توصية", "en": "recommendation"},
}
TO_CONFIRM = {"fr": "à confirmer", "ar": "للتأكيد", "en": "to be confirmed"}

SAVE_STATUS: dict[str, dict[str, str]] = {
    "already_safe": {"fr": "déjà sous le seuil", "ar": "تحت العتبة أصلا", "en": "already under the threshold"},
    "saved": {"fr": "peut être sauvé", "ar": "يمكن إنقاذه", "en": "can be saved"},
    "cannot_save": {"fr": "ne peut pas être sauvé par ces leviers", "ar": "لا يمكن إنقاذه بهذه الإجراءات", "en": "cannot be saved with these levers"},
    "expired": {"fr": "offres expirées", "ar": "انتهت صلاحية العروض", "en": "offers expired"},
    "not_open": {"fr": "non ouvert", "ar": "غير مفتوح", "en": "not open"},
    "missing_dates": {"fr": "dates manquantes", "ar": "تواريخ ناقصة", "en": "missing dates"},
}

# sentence templates: `{date}` (ISO) or `{days}` is filled by code from the SaveAction, never from its description
LEVER: dict[str, dict[str, str]] = {
    "sign_within": {"fr": "signer au plus tard {days} jours après le conseil",
                    "ar": "التوقيع في أجل أقصاه {days} يوما بعد مجلس الإدارة", "en": "sign within {days} days after the board"},
    "report_by": {"fr": "rapport d'évaluation au plus tard le {date}",
                  "ar": "تقرير التقييم في أجل أقصاه {date}", "en": "evaluation report by {date}"},
    "commission_session": {"fr": "séance de commission le {date}",
                           "ar": "جلسة اللجنة بتاريخ {date}", "en": "committee session on {date}"},
    "board_session": {"fr": "séance du conseil le {date}",
                      "ar": "جلسة مجلس الإدارة بتاريخ {date}", "en": "board session on {date}"},
}
LEVER_NAME: dict[str, dict[str, str]] = {
    "sign_within": {"fr": "signature après le conseil", "ar": "التوقيع بعد مجلس الإدارة", "en": "signature after the board"},
    "report_by": {"fr": "rapport d'évaluation", "ar": "تقرير التقييم", "en": "evaluation report"},
    "commission_session": {"fr": "séance de commission", "ar": "جلسة اللجنة", "en": "committee session"},
    "board_session": {"fr": "séance du conseil", "ar": "جلسة مجلس الإدارة", "en": "board session"},
}
LEVER_SLOT = {"sign_within": "days", "report_by": "date", "commission_session": "date", "board_session": "date"}
DATE_UNSPECIFIED = {"fr": "date non précisée", "ar": "التاريخ غير محدد", "en": "date not specified"}

SOLVER_STATUS: dict[str, dict[str, str]] = {
    "OPTIMAL": {"fr": "optimal", "ar": "أمثل", "en": "optimal"},
    "FEASIBLE": {"fr": "réalisable", "ar": "ممكن", "en": "feasible"},
    "INFEASIBLE": {"fr": "infaisable", "ar": "غير ممكن", "en": "infeasible"},
    "MODEL_INVALID": {"fr": "modèle invalide", "ar": "نموذج غير صالح", "en": "invalid model"},
    "UNKNOWN": {"fr": "inconnu", "ar": "غير معروف", "en": "unknown"},
}

SIMULATED_NOTE = {
    "fr": "Risques simulés, ce ne sont pas des mesures.",
    "ar": "المخاطر محاكاة وليست قياسات.", "en": "Risks are simulated, not measurements.",
}
SIMULATED_WORD = {"fr": SIMULATED, "ar": SIMULATED_AR, "en": SIMULATED_EN}

# the label of the draft shown with a reply; `fr` equals the stored draft's label (`proc_drafts` DRAFT_LABEL)
DRAFT_LABEL = {"fr": "projet à valider", "ar": "مشروع للمصادقة", "en": "draft to validate"}

# the alternatives of a save proposal, by the key `proc_or` gives them; `fr` is proc_or's own sentence
ALTERNATIVE: dict[str, dict[str, str]] = {
    "extend_offer_validity": {
        "fr": "Vérifier avec le juriste la possibilité de demander aux soumissionnaires la prolongation de la "
              "validité de leurs offres (à confirmer).",
        "ar": "التحقق مع المستشار القانوني من إمكانية مطالبة المتنافسين بتمديد صلاحية عروضهم (للتأكيد).",
        "en": "Check with the legal adviser whether the bidders can be asked to extend the validity of their "
              "offers (to be confirmed).",
    },
    "relaunch_consultation": {
        "fr": "Préparer la relance de la consultation si la prolongation n'est pas possible.",
        "ar": "إعداد إعادة طرح الاستشارة إذا لم يكن التمديد ممكنا.",
        "en": "Prepare the relaunch of the consultation if the extension is not possible.",
    },
}
# an alternative without a key (a hand-built result): English never shows the French text
ALTERNATIVE_UNKEYED = {"en": "A further option outside the model exists, to be confirmed."}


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
    """Replace the trailing `(simulé)` / `(constaté)` of a risk display by its Arabic or English word."""
    lang = lang_of(language)
    if lang == "fr":
        return display
    words = ((SIMULATED, SIMULATED_AR), (OBSERVED, OBSERVED_AR)) if lang == "ar" else \
        ((SIMULATED, SIMULATED_EN), (OBSERVED, OBSERVED_EN))
    for fr_word, ar_word in words:
        suffix = f"({fr_word})"
        if display.endswith(suffix):
            return display[: -len(suffix)] + f"({ar_word})"
    return display


def lot_label(n: int, lot_id: str, language: str) -> str:
    """`AO <n>` plus `, lot <k>` for a lot of a multi-lot tender (id `<n>.<k>`)."""
    index = lot_id.split(".", 1)[1] if "." in lot_id else None
    if lang_of(language) == "en":
        return f"tender {n}" + (f", lot {index}" if index else "")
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
