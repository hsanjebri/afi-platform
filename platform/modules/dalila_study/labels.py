"""Every heading, field name and sentence of the study, in French, Arabic (Modern Standard) and English.

The Arabic wording awaits review by an Arabic-speaking colleague. Numbers are formatted here with Western digits.
"""
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

LABELS: dict[str, dict[str, str]] = {
    "title": {"fr": "Étude de projet", "ar": "دراسة المشروع", "en": "Project study"},
    "subject_zone": {"fr": "Zone industrielle", "ar": "المنطقة الصناعية", "en": "Industrial area"},
    "subject_lot": {"fr": "Lot industriel", "ar": "القطعة الصناعية", "en": "Industrial plot"},
    "section_characteristics": {"fr": "Caractéristiques", "ar": "الخصائص", "en": "Characteristics"},
    "section_proximity": {"fr": "Proximité", "ar": "القرب من البنى التحتية", "en": "Proximity"},
    "section_services": {"fr": "Services à proximité", "ar": "الخدمات القريبة", "en": "Nearby services"},
    "section_amenities": {"fr": "Équipements de la zone", "ar": "تجهيزات المنطقة", "en": "Area facilities"},
    "section_ranking": {"fr": "Classement", "ar": "الترتيب", "en": "Ranking"},
    "section_incentives": {"fr": "Incitations", "ar": "الحوافز", "en": "Incentives"},
    "field_name": {"fr": "Nom", "ar": "الاسم", "en": "Name"},
    "field_area_total": {"fr": "Superficie totale (m²)", "ar": "المساحة الجملية (م²)", "en": "Total area (m²)"},
    "field_area_to_develop": {
        "fr": "Superficie à aménager (m²)", "ar": "المساحة المزمع تهيئتها (م²)", "en": "Area to develop (m²)",
    },
    "field_created_year": {"fr": "Année de création", "ar": "سنة الإحداث", "en": "Year created"},
    "field_sanitized": {"fr": "Assainie", "ar": "مهيأة للتطهير", "en": "Sanitised"},
    "field_sanitation_year": {"fr": "Année d'assainissement", "ar": "سنة التطهير", "en": "Sanitation year"},
    "field_lot_count": {"fr": "Nombre de lots", "ar": "عدد القطع", "en": "Number of plots"},
    "field_direct_jobs": {"fr": "Emplois directs", "ar": "مواطن الشغل المباشرة", "en": "Direct jobs"},
    "field_lot_number": {"fr": "Numéro du lot", "ar": "رقم القطعة", "en": "Plot number"},
    "field_lot_area": {"fr": "Superficie du lot (m²)", "ar": "مساحة القطعة (م²)", "en": "Plot area (m²)"},
    "field_rank": {"fr": "Rang", "ar": "الرتبة", "en": "Rank"},
    "field_zone": {"fr": "Zone", "ar": "المنطقة", "en": "Area"},
    "field_score": {"fr": "Note", "ar": "النقطة", "en": "Score"},
    "field_distance": {"fr": "Distance", "ar": "المسافة", "en": "Distance"},
    "unit_km": {"fr": "km", "ar": "كم", "en": "km"},
    "yes": {"fr": "oui", "ar": "نعم", "en": "yes"},
    "no": {"fr": "non", "ar": "لا", "en": "no"},
    "unknown": {"fr": "inconnue", "ar": "غير معروفة", "en": "unknown"},
    "none_recorded": {
        "fr": "aucune donnée enregistrée", "ar": "لا توجد بيانات مسجلة", "en": "none recorded",
    },
    "straight_line": {"fr": "à vol d'oiseau", "ar": "على خط مستقيم", "en": "as the crow flies"},
    "footer_simulated": {"fr": "simulé", "ar": "محاكاة", "en": "simulated"},
    "ranking_simulated": {
        "fr": "simulé — pondérations à confirmer par l'AFI",
        "ar": "محاكاة — الأوزان في انتظار تأكيد الوكالة",
        "en": "simulated — weights to be confirmed by AFI",
    },
    "incentives_empty": {
        "fr": "Aucune incitation n'est enregistrée pour l'instant : le catalogue n'a pas de source écrite.",
        "ar": "لا توجد حوافز مسجلة حاليا لأن الدليل لا يستند إلى مصدر مكتوب.",
        "en": "No incentive is recorded yet, because the catalogue has no written source.",
    },
    "to_confirm": {"fr": "à confirmer", "ar": "في انتظار التأكيد", "en": "to be confirmed"},
    "name_masked": {"fr": "nom masqué", "ar": "الاسم محجوب", "en": "name withheld"},
    "out_of_top": {
        "fr": "hors des 20 premiers sur {n} lots",
        "ar": "خارج المراتب العشرين الأولى من بين {n} قطعة",
        "en": "outside the first 20 of {n} plots",
    },
    "subject_rank": {"fr": "Rang de ce lot : {rank}", "ar": "رتبة هذه القطعة: {rank}", "en": "Rank of this plot: {rank}"},
    "area_criterion_unused": {
        "fr": "critère de superficie non utilisé",
        "ar": "لم يتم اعتماد معيار المساحة",
        "en": "area criterion not used",
    },
    "zone_code": {"fr": "Zone {code}", "ar": "المنطقة {code}", "en": "Zone {code}"},
    "lot_code": {"fr": "Lot {lot_id}", "ar": "القطعة {lot_id}", "en": "Plot {lot_id}"},
    "page": {"fr": "Page {n}", "ar": "صفحة {n}", "en": "Page {n}"},
    "closing": {
        "fr": "Ce document a été produit par du code à partir des données de l'AFI ; aucun modèle de langage ne l'a rédigé.",
        "ar": "أُنتجت هذه الوثيقة برمجيا انطلاقا من معطيات الوكالة، ولم يكتبها أي نموذج لغوي.",
        "en": "This document was produced by code from AFI's data; no language model wrote it.",
    },
}

CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "bank": {"fr": "Banque", "ar": "بنك", "en": "Bank"},
    "clinique": {"fr": "Clinique", "ar": "مصحة", "en": "Private clinic"},
    "college": {"fr": "Collège", "ar": "معهد إعدادي", "en": "Middle school"},
    "ecole": {"fr": "École", "ar": "مدرسة", "en": "School"},
    "faculte": {"fr": "Faculté", "ar": "كلية", "en": "University faculty"},
    "hospital": {"fr": "Hôpital", "ar": "مستشفى", "en": "Hospital"},
    "hotel": {"fr": "Hôtel", "ar": "نزل", "en": "Hotel"},
    "lycee": {"fr": "Lycée", "ar": "معهد ثانوي", "en": "High school"},
    "parking": {"fr": "Parking", "ar": "موقف سيارات", "en": "Car park"},
    "poste": {"fr": "Bureau de poste", "ar": "مكتب بريد", "en": "Post office"},
    "restaurant": {"fr": "Restaurant", "ar": "مطعم", "en": "Restaurant"},
    "other": {"fr": "Autre service", "ar": "خدمة أخرى", "en": "Other service"},
}

KIND_LABELS: dict[str, dict[str, str]] = {
    "airport": {"fr": "Aéroport", "ar": "مطار", "en": "Airport"},
    "port": {"fr": "Port", "ar": "ميناء", "en": "Port"},
    "station": {"fr": "Gare ferroviaire", "ar": "محطة قطار", "en": "Railway station"},
    "motorway": {"fr": "Autoroute", "ar": "طريق سيارة", "en": "Motorway"},
    "main_road": {"fr": "Route principale", "ar": "طريق رئيسية", "en": "Main road"},
    "electricity": {"fr": "Électricité", "ar": "كهرباء", "en": "Electricity"},
    "drinking_water": {"fr": "Eau potable", "ar": "ماء صالح للشرب", "en": "Drinking water"},
    "natural_gas": {"fr": "Gaz naturel", "ar": "غاز طبيعي", "en": "Natural gas"},
    "maintenance": {"fr": "Maintenance", "ar": "صيانة", "en": "Maintenance"},
    "telephone": {"fr": "Téléphone", "ar": "هاتف", "en": "Telephone"},
    "sanitation": {"fr": "Assainissement", "ar": "تطهير", "en": "Sanitation"},
}

_TENTH = Decimal("0.1")
_HUNDREDTH = Decimal("0.01")


def format_km(km: Decimal | None, lang: str) -> str:
    """One decimal, rounded half up; a decimal comma in French, a point otherwise; None gives "unknown"."""
    if km is None:
        return LABELS["unknown"][lang]
    text = format(km.quantize(_TENTH, rounding=ROUND_HALF_UP), "f")
    return text.replace(".", ",") if lang == "fr" else text


def format_int(n: int) -> str:
    return str(n)


def format_score(score: Decimal) -> str:
    """Two decimals, rounded down."""
    return format(score.quantize(_HUNDREDTH, rounding=ROUND_DOWN), "f")
