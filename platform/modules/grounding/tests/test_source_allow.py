"""Over-rejection is measured: plain one-sentence summaries with no fact pass against a source full of facts."""

import pytest

from modules.grounding.contract import source_problems

SOURCES = [
    "Avis n° 12/2026 relatif à la fourniture de matériel, article 5, publié le 03/04/2026",
    "Référence AO-45, ouverture le 3 mars 2026, voir exemple.tn/avis",
    "نشر بتاريخ 12 مارس 2026، الفصل 5، عدد 7",
]

FRENCH = [
    "Le ministère publie une circulaire sur la passation des marchés publics.",
    "La direction informe les fournisseurs des nouvelles modalités de dépôt.",
    "Cette publication concerne la fourniture de matériel informatique.",
    "Le portail annonce un avis relatif à la maintenance des locaux.",
    "Le document précise les conditions de participation des candidats.",
    "La commission examine les dossiers déposés par les entreprises.",
    "Le texte rappelle les obligations de transparence de l'acheteur public.",
    "L'avis invite les opérateurs économiques à consulter le cahier des charges.",
    "Le ministère présente une note sur la réforme des procédures.",
    "Cette annonce porte sur l'entretien des bâtiments administratifs.",
]

ARABIC = [
    "تنشر الوزارة منشورا حول إجراءات إبرام الصفقات العمومية.",
    "تعلن الإدارة عن طلب عروض لتوريد معدات مكتبية.",
    "يتعلق هذا الإعلان بصيانة المباني الإدارية.",
    "توضح الوثيقة شروط مشاركة المترشحين في الصفقة.",
    "تدعو الجهة المشترية المتعهدين إلى الاطلاع على كراس الشروط.",
    "تذكر الوزارة بواجب الشفافية في الشراء العمومي.",
    "يخص هذا الملخص إعلانا عن اقتناء تجهيزات إعلامية.",
    "تقدم اللجنة ملاحظات حول طريقة تقديم الملفات.",
]


@pytest.mark.parametrize("text", FRENCH + ARABIC)
def test_plain_summaries_pass(text):
    assert source_problems(text, SOURCES) == []


def test_enough_cases():
    assert len(FRENCH) >= 8
    assert len(ARABIC) >= 8
