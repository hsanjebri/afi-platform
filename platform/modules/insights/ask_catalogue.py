"""The fixed list of metrics of "ask the data": names, definitions, units and the phrases that ask for each."""
from modules.insights.ask_text import term
from modules.insights.contract import MetricId, MetricInfo

_COMMON = ["governorate", "zone", "procedure", "step", "period"]

CATALOGUE: tuple[MetricInfo, ...] = (
    MetricInfo(
        id="late_tenders",
        name_fr="Appels d'offres en retard", name_ar="طلبات العروض المتأخرة",
        definition_fr=("Appels d'offres lancés, ni signés ni infructueux, dont l'offre a expiré : "
                       "la date du jour est après J120 (ouverture + 121 jours)."),
        definition_ar="طلبات العروض المطلقة، غير الممضاة وغير الفاشلة، التي انتهت صلاحية عروضها: تاريخ اليوم بعد J120.",
        unit_fr="appels d'offres", unit_ar="طلبات عروض", filters=list(_COMMON), risk=False,
    ),
    MetricInfo(
        id="open_tenders",
        name_fr="Appels d'offres en cours", name_ar="طلبات العروض الجارية",
        definition_fr="Appels d'offres lancés, ni signés ni infructueux, ayant au moins un lot à une étape en cours.",
        definition_ar="طلبات العروض المطلقة، غير الممضاة وغير الفاشلة، التي لها قسط واحد على الأقل في مرحلة جارية.",
        unit_fr="appels d'offres", unit_ar="طلبات عروض", filters=list(_COMMON), risk=False,
    ),
    MetricInfo(
        id="near_j120_lots",
        name_fr="Lots proches de J120", name_ar="الأقساط القريبة من J120",
        definition_fr=("Lots lancés dont la validité de l'offre se termine dans les 45 jours : "
                       "J120 moins 45 jours atteint, J120 non dépassé."),
        definition_ar="الأقساط المطلقة التي تنتهي صلاحية عروضها خلال 45 يوما: بلوغ J120 ناقص 45 يوما دون تجاوز J120.",
        unit_fr="lots", unit_ar="أقساط", filters=list(_COMMON), risk=True,
    ),
    MetricInfo(
        id="avg_evaluation_days",
        name_fr="Durée moyenne d'évaluation", name_ar="متوسط مدة التقييم",
        definition_fr=("Moyenne, en jours, entre l'envoi en évaluation et le rapport d'évaluation, "
                       "sur les lots ayant les deux dates."),
        definition_ar="المتوسط بالأيام بين إرسال الملف للتقييم وتقرير التقييم، على الأقساط التي لها التاريخان.",
        unit_fr="jours", unit_ar="أيام", filters=["governorate", "zone", "procedure", "period"], risk=False,
    ),
    MetricInfo(
        id="completion_forecast",
        name_fr="Prévision d'achèvement", name_ar="توقع الانتهاء",
        definition_fr=("Fourchette P10 / P50 / P90 de la date de signature du dernier lot ouvert, "
                       "par simulation sur les durées observées."),
        definition_ar="مجال P10 / P50 / P90 لتاريخ إمضاء آخر قسط مفتوح، بمحاكاة على المدد الملاحظة.",
        unit_fr="dates", unit_ar="تواريخ", filters=["governorate", "zone", "procedure"], risk=True,
    ),
)

_FR_NOUNS = ("appels offres", "appel offres", "ao", "marches", "marche", "marches publics", "marche public")
_AR_NOUNS = ("طلبات عروض", "طلب عروض", "صفقات", "صفقة", "مناقصات", "مناقصة")
TENDER_NOUNS: tuple[tuple[str, ...], ...] = tuple(term(n) for n in (*_FR_NOUNS, *_AR_NOUNS))


def _with(nouns: tuple[tuple[str, ...], ...], words: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return tuple(dict.fromkeys(n + term(w) for n in nouns for w in words))


_LATE = ("retard", "متأخرة", "متأخر", "متأخرات")
_OPEN = ("cours", "ouverts", "ouvert", "ouvertes", "ouverte", "جارية", "جاري", "مفتوحة", "مفتوح")

PHRASES: dict[MetricId, tuple[tuple[str, ...], ...]] = {
    "late_tenders": _with(TENDER_NOUNS, _LATE),
    "open_tenders": _with(TENDER_NOUNS, _OPEN),
    "near_j120_lots": tuple(term(t) for t in (
        "lots proches j120", "lots proche j120", "lots j120 proche", "lots pres j120", "اقساط قريبة j120")),
    "avg_evaluation_days": tuple(term(t) for t in (
        "duree moyenne evaluation", "delai moyen evaluation", "temps moyen evaluation",
        "معدل مدة تقييم", "متوسط مدة تقييم")),
    "completion_forecast": tuple(term(t) for t in (
        "prevision achevement", "date fin probable", "date fin prevue", "توقع انتهاء", "موعد انتهاء متوقع")),
}


def available(include_risk: bool) -> list[MetricInfo]:
    """The metrics a reader may ask for: risk-derived ones only for risk readers."""
    return [m for m in CATALOGUE if include_risk or not m.risk]
