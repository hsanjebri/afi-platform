"""dalila_conversation texts: every word the visitor reads outside the model's one-sentence introduction.

Written here in French and Arabic, digit-free when the agent contract validates them (`DALILA_TEXTS`), and
filled by code (`{n}`, the candidate count) elsewhere. Nothing here states a price, a date or a legal rule.
"""
from typing import Final

# The keys of `agent.contract.TEXT_KEYS`: what the skeleton may need, never shown as the visitor's answer alone.
DALILA_TEXTS: Final[dict[str, dict[str, str]]] = {
    "fallback_header": {
        "fr": "Je n'ai pas pu rédiger une phrase fiable. Voici les lots calculés par le code :",
        "ar": "تعذّر عليّ صياغة جملة موثوقة. هذه هي القطع المحسوبة آليا :",
    },
    "needs_input": {
        "fr": "Il manque une information pour classer les lots.",
        "ar": "تنقص معلومة لترتيب القطع.",
    },
    "unavailable": {
        "fr": "Le service de réponse est momentanément indisponible.",
        "ar": "خدمة الإجابة غير متاحة مؤقتا.",
    },
    "tool_failed": {
        "fr": "Les données des zones sont indisponibles : le classement n'a pas pu être calculé.",
        "ar": "بيانات المناطق غير متاحة : تعذّر حساب الترتيب.",
    },
    "refused": {
        "fr": "Cette demande ne peut pas être traitée dans les conditions actuelles.",
        "ar": "لا يمكن معالجة هذا الطلب في الظروف الحالية.",
    },
    "fact_label": {
        "fr": "Élément",
        "ar": "العنصر",
    },
}

# The question the agent is asked at the ranking step: code-written, no digit, the visitor's text is not sent.
RANK_QUESTION: Final[dict[str, str]] = {
    "fr": "Classe les lots de cette zone pour la surface demandée.",
    "ar": "رتّب قطع هذه المنطقة حسب المساحة المطلوبة.",
}

TEXTS: Final[dict[str, dict[str, str]]] = {
    "question_governorate": {
        "fr": "Dans quel gouvernorat cherchez-vous un terrain ?",
        "ar": "في أي ولاية تبحث عن أرض ؟",
    },
    "question_zone": {
        "fr": "Dans quelle zone industrielle ?",
        "ar": "في أي منطقة صناعية ؟",
    },
    "question_area": {
        "fr": "Quelle surface vous faut-il ? Indiquez un seul nombre entier.",
        "ar": "ما هي المساحة التي تحتاجونها ؟ اذكروا عددا صحيحا واحدا.",
    },
    "restate_area": {
        "fr": "Je n'ai pas compris la surface : indiquez un seul nombre entier, sans virgule ni hectare.",
        "ar": "لم أفهم المساحة : اذكروا عددا صحيحا واحدا دون فاصلة ولا هكتار.",
    },
    "restate_choice": {
        "fr": "Choisissez une option parmi les boutons proposés.",
        "ar": "اختاروا أحد الخيارات المعروضة.",
    },
    "none_found": {
        "fr": "Aucun lot ne correspond à cette zone et à cette surface. Élargissez la zone ou recommencez.",
        "ar": "لا توجد أي قطعة مطابقة لهذه المنطقة وهذه المساحة. وسّعوا المنطقة أو ابدأوا من جديد.",
    },
    "fewer_than_three": {
        "fr": "Seuls {n} lots correspondent à votre demande.",
        "ar": "لا توجد سوى {n} قطع مطابقة لطلبكم.",
    },
    # the count-specific forms of "fewer_than_three" (Arabic agreement; French singular): `render.code_text` picks
    # `<key>_<n>` when it exists
    "fewer_than_three_1": {
        "fr": "Seul 1 lot correspond à votre demande.",
        "ar": "لا توجد سوى قطعة واحدة مطابقة لطلبكم.",
    },
    "fewer_than_three_2": {
        "fr": "Seuls 2 lots correspondent à votre demande.",
        "ar": "لا توجد سوى قطعتين مطابقتين لطلبكم.",
    },
    "intro_fallback": {
        "fr": "Voici les lots les plus proches de votre demande, calculés par le code.",
        "ar": "هذه هي القطع الأقرب إلى طلبكم، محسوبة آليا.",
    },
    "done": {
        "fr": "Votre préférence est enregistrée. Aucune réservation n'est faite : une personne de l'AFI décide.",
        "ar": "تم تسجيل اختياركم. لا يتم أي حجز : شخص من الوكالة يقرّر.",
    },
}
