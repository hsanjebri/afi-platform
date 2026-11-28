"""Over-rejection is measured: ordinary sentences of a briefing, placed around code-built facts, give no problem."""

import pytest

from modules.agent.contract import Fact
from modules.proc_assistant.grounding import grounding_problems

FACT_LINES = [
    "AO 901, lot 1 : risque 62 % (simulé), étape bloquante : évaluation",
    "AO 902, lot 2 : non calculable",
    "Résumé : 2 lots à risque (simulé), délai moyen 12 jours",
]
AR_FACT_LINES = [
    "AO 901، اللوت 1 : الخطر 62 % (محاكاة)، المرحلة المعطلة : التقييم",
    "AO 902، اللوت 2 : غير قابل للحساب",
    "الملخص : 2 صفقات معرضة للخطر (محاكاة)",
]

FRENCH = [
    "Voici la situation du portefeuille.",
    "Le dossier est complet.",
    "Voici une synthèse des marchés suivis.",
    "Nos marchés suivis sont listés ci-dessous.",
    "Le lot est bloqué à l'étape de l'évaluation.",
    "La commission doit se réunir avant l'expiration de l'offre.",
    "Je vous recommande de traiter ce marché en priorité.",
    "La relance du fournisseur est à préparer par un agent.",
    "Cette information provient de l'outil de suivi.",
    "Le délai de validité de l'offre arrive à échéance bientôt.",
    "Voici les marchés qui demandent votre attention.",
    "La décision reste à la direction générale.",
    "Le résultat dépend des hypothèses du simulateur.",
    "Les lots suivants sont à surveiller de près.",
    "Voici le détail par étape de la procédure.",
    "Le cahier des charges est en cours de validation.",
    "Ce marché est en attente de la commission.",
    "Les risques calculés sont indiqués pour les lots, ligne par ligne.",
    "Voyez aussi le tableau de bord pour le détail.",
    "Le calendrier des séances est proposé ci-dessous.",
    "Il faut confirmer ce point avec le service juridique.",
    "Le dernier point de la liste est non calculable.",
    "Ce lot est le plus urgent de la liste.",
    "Une synthèse est disponible pour la direction.",
    "L'assistant prépare, la direction décide.",
    "Rien n'est envoyé depuis cet outil.",
]
ARABIC = [
    "هذه وضعية المحفظة الحالية.",
    "الملف مكتمل.",
    "الحماية القانونية للملف",
    "يوم الثلاثاء وفي الأربعاء تجتمع اللجنة.",
    "أثناء التقييم لا يتغير الترتيب.",
    "التسعيرة والأثمان محفوظة في الملف.",
    "قائمة المستندات دائما متاحة.",
    "الأولوية للملف المستعجل.",
    "نظام موحد للأحداث.",
    "مستند التسليم وإجراءات الاستلام.",
    "المساحة بالمتر المربع غير معنية.",
    "الفصل المتعلق بالآجال واضح.",
    "تاريخ مايو غير مقصود هنا.",
    "ننصح بمعالجة هذه الصفقة بأولوية.",
    "القرار يبقى بيد الإدارة العامة.",
    "لا يرسل هذا المساعد أي رسالة.",
    "تم إعداد مسودة بانتظار المراجعة.",
    "اللجنة مدعوة للاجتماع قبل انتهاء العرض.",
    "المرحلة المعطلة مذكورة في كل سطر.",
    "يرجى مراجعة لوحة القيادة للتفصيل.",
    "هذه المعلومات من أداة المتابعة.",
    "الاستشارة مفتوحة للمتنافسين.",
    "المورد مطالب بالرد في الأجل.",
]
TUNISIAN = [
    "هاذي وضعية الصفقات إلي نتبعوهم.",
    "الصفقة هاذي موقوفة في مرحلة التقييم.",
    "لازم اللجنة تجتمع قبل ما تفوت العرض.",
    "نوصيك تبدا بهاذي الصفقة.",
    "القرار عندك إنت.",
    "ما نبعثوش حتى حاجة من هنا.",
    "المسودة تستنى مراجعتك.",
    "شوف لوحة القيادة باش تعرف التفاصيل.",
    "الملف ناقصو وثيقة.",
    "هاذي الصفقة تحتاج انتباه.",
    "الجلسة الجاية قريبة.",
]

# Measured over-rejections (kept out of the must-pass list, reported to the planner): the adverb « أولا »
# (firstly) is the ordinal stem `اول`, and « حقيقي » (real) is a measured word.
MEASURED_OVER_REJECTIONS = ["ننصح بمعالجة هذه الصفقة أولا.", "هذه الأرقام حقيقي."]

# Known over-rejections: ordinary sentences the word rules now reject on purpose (over-rejection stays preferred).
# Moved here, with the reason, from the must-pass lists above. The label « simulé » lives inside each code-built
# line, so a model sentence that asserts or denies simulation or measurement is a measured claim.
KNOWN_OVER_REJECTIONS = [
    "Les risques ci-dessous sont simulés.",  # simulé: asserts the nature of the risk
    "المخاطر المبينة أدناه محاكاة.",  # محاكاة: same, Arabic
    "المخاطر هاذي تقدير موش قياس للواقع.",  # قياس: denies measurement
    "Le dossier est confirmé et tout est prêt.",  # tout
]

SENTENCES = [("fr", s) for s in FRENCH] + [("ar", s) for s in ARABIC + TUNISIAN]


def _facts(lines: list[str]) -> list[Fact]:
    return [
        Fact(token=f"⟦F{i}⟧", display=line, kind="span", source="tool", tool="lots_at_risk")
        for i, line in enumerate(lines, 1)
    ]


def _reply(sentence: str, lines: list[str]) -> str:
    return f"{sentence}\n{lines[0]}.\n{lines[1]}.\n{sentence}\n{lines[2]}.\n{sentence}"


def test_list_sizes():
    assert len(FRENCH) >= 20
    assert len(ARABIC) + len(TUNISIAN) >= 30
    assert len(SENTENCES) >= 50


@pytest.mark.parametrize(("language", "sentence"), SENTENCES)
def test_ordinary_sentences_pass(language, sentence):
    lines = FACT_LINES if language == "fr" else AR_FACT_LINES
    assert grounding_problems(_reply(sentence, lines), _facts(lines)) == []


@pytest.mark.parametrize("sentence", KNOWN_OVER_REJECTIONS)
def test_known_over_rejections_are_still_rejected(sentence):
    lines = AR_FACT_LINES if any("؀" <= ch <= "ۿ" for ch in sentence) else FACT_LINES
    assert grounding_problems(_reply(sentence, lines), _facts(lines)) != []
