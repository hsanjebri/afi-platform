"""Every string the assistant shows, written by code in French and Arabic as str.format templates.

`FIELDS[key]` lists the placeholders a template may use; a test keeps the two in step."""
import re
import unicodedata
from datetime import date
from decimal import Decimal

LANGS = ("fr", "ar")

TEXTS: dict[str, dict[str, str]] = {
    # sentences
    "amount": {"fr": "Montant retenu : {amount} DT toutes taxes comprises.",
               "ar": "المبلغ المعتمد: {amount} د.ت بكل الأداءات."},
    "category": {"fr": "Catégorie retenue : {category}.",
                 "ar": "الصنف المعتمد: {category}."},
    "procedure": {"fr": "Procédure : {procedure}.", "ar": "المسطرة: {procedure}."},
    "procedure_simplified": {"fr": "procédure simplifiée", "ar": "المسطرة المبسطة"},
    "procedure_on_bound": {"fr": "montant sur une borne : procédure à confirmer par une personne",
                           "ar": "المبلغ على الحد: المسطرة تؤكدها جهة بشرية"},
    "procedure_undetermined": {"fr": "procédure non fixée par le catalogue pour ce montant : à confirmer",
                               "ar": "المسطرة غير محددة في الدليل لهذا المبلغ: تحتاج إلى تأكيد"},
    "committee_to_confirm": {"fr": "Commission compétente : à confirmer ({reason}).",
                             "ar": "اللجنة المختصة: تحتاج إلى تأكيد ({reason})."},
    "committee_routed": {"fr": "Commission compétente : {committee}.", "ar": "اللجنة المختصة: {committee}."},
    "committee_reason_no_routing_rule_for_stage": {
        "fr": "aucune règle d'orientation pour cette étape", "ar": "لا توجد قاعدة توجيه لهذه المرحلة"},
    "committee_reason_no_matching_route": {
        "fr": "aucune règle ne correspond au dossier", "ar": "لا توجد قاعدة تنطبق على الملف"},
    "committee_reason_ambiguous_routes": {
        "fr": "plusieurs commissions possibles", "ar": "عدة لجان ممكنة"},
    "committee_reason_routing_rule_not_confirmed": {
        "fr": "règle d'orientation non confirmée", "ar": "قاعدة التوجيه غير مؤكدة"},
    "committee_reason_unknown": {"fr": "motif non précisé", "ar": "السبب غير محدد"},
    "invitation": {"fr": "Convocation des membres au moins {days} jours ouvrables avant l'ouverture des plis.",
                   "ar": "استدعاء الأعضاء قبل فتح العروض بما لا يقل عن {days} أيام عمل."},
    "citation": {"fr": "Article {article}, version {version} ({basis}).",
                 "ar": "الفصل {article}، النسخة {version} ({basis})."},
    "citation_no_version": {"fr": "Article {article} ({basis}).", "ar": "الفصل {article} ({basis})."},
    "article": {"fr": "Article {article}, version {version} en vigueur.",
                "ar": "الفصل {article}، النسخة {version} السارية."},
    "article_not_found": {"fr": "Article introuvable dans la version en vigueur.",
                          "ar": "الفصل غير موجود في النسخة السارية."},
    "search_hit": {"fr": "Passage proche : article {article}, version {version}.",
                   "ar": "مقطع قريب: الفصل {article}، النسخة {version}."},
    "search_unavailable": {"fr": "Recherche juridique indisponible.", "ar": "البحث القانوني غير متاح."},
    "search_empty": {"fr": "Aucun passage trouvé.", "ar": "لم يتم العثور على أي مقطع."},
    "tender_status": {"fr": "Statut du marché : {status}.", "ar": "حالة الصفقة: {status}."},
    "tender_nature": {"fr": "Nature du marché : {nature}.", "ar": "طبيعة الصفقة: {nature}."},
    "tender_j120": {"fr": "Fin de validité contractuelle des offres (J120) : {date}.",
                    "ar": "نهاية صلوحية العروض تعاقديا (ي120): {date}."},
    "tender_legal_end": {"fr": "Fin de validité légale des offres : {date} (article {article}, version {version}).",
                         "ar": "نهاية الصلوحية القانونية للعروض: {date} (الفصل {article}، النسخة {version})."},
    "tender_legal_end_to_confirm": {"fr": "Fin de validité légale des offres : à confirmer.",
                                    "ar": "نهاية الصلوحية القانونية للعروض: تحتاج إلى تأكيد."},
    "tender_days_left": {"fr": "Jours restants avant la fin de validité : {days}.",
                         "ar": "الأيام المتبقية قبل نهاية الصلوحية: {days}."},
    "tender_risk": {"fr": "Risque d'expiration des offres : {risk} ({qualifier}).",
                    "ar": "خطر انتهاء صلوحية العروض: {risk} ({qualifier})."},
    "tender_risk_unscored": {"fr": "Risque d'expiration des offres : non calculé.",
                             "ar": "خطر انتهاء صلوحية العروض: غير محسوب."},
    "qualifier_simulated": {"fr": "simulé", "ar": "محاكاة"},
    "qualifier_observed": {"fr": "constaté", "ar": "معاين"},
    # tender status names (one per TenderStatus value)
    "tender_status_not_launched": {"fr": "non lancé", "ar": "لم تنطلق"},
    "tender_status_published": {"fr": "publié", "ar": "منشورة"},
    "tender_status_opened": {"fr": "offres ouvertes", "ar": "العروض مفتوحة"},
    "tender_status_under_evaluation": {"fr": "en évaluation", "ar": "قيد التقييم"},
    "tender_status_evaluated": {"fr": "évalué", "ar": "تم تقييمها"},
    "tender_status_at_commission": {"fr": "en commission", "ar": "لدى اللجنة"},
    "tender_status_approved_waiting_signature": {"fr": "approuvé, en attente de signature",
                                                 "ar": "تمت الموافقة، في انتظار الإمضاء"},
    "tender_status_signed": {"fr": "signé", "ar": "ممضاة"},
    "tender_status_unsuccessful": {"fr": "infructueux", "ar": "غير مجدية"},
    "tender_status_unknown": {"fr": "statut non reconnu", "ar": "حالة غير معروفة"},
    # names
    "nature_works": {"fr": "travaux", "ar": "أشغال"},
    "nature_supplies": {"fr": "fournitures", "ar": "لوازم"},
    "nature_services": {"fr": "services", "ar": "خدمات"},
    "nature_studies": {"fr": "études", "ar": "دراسات"},
    "category_works": {"fr": "travaux", "ar": "أشغال"},
    "category_it_telecom_studies_and_supplies": {
        "fr": "études et fournitures informatiques et télécoms", "ar": "دراسات ولوازم الإعلامية والاتصالات"},
    "category_other_supplies_and_services": {
        "fr": "autres fournitures et services", "ar": "لوازم وخدمات أخرى"},
    "category_other_studies": {"fr": "autres études", "ar": "دراسات أخرى"},
    # status clauses and bases
    "status_to_confirm": {"fr": "Règle non confirmée : aucune confirmation enregistrée.",
                          "ar": "قاعدة غير مؤكدة: لا يوجد تأكيد مسجل."},
    "status_inactive": {"fr": "Règle inactive.", "ar": "قاعدة غير مفعلة."},
    "status_missing_confirmation": {"fr": "aucune confirmation enregistrée", "ar": "لا يوجد تأكيد مسجل"},
    "status_missing_article": {"fr": "article absent du texte chargé", "ar": "الفصل غير موجود في النص المحمل"},
    "status_missing_fictitious": {"fr": "texte fictif : ne peut pas confirmer", "ar": "نص وهمي: لا يمكنه التأكيد"},
    "status_missing_other": {"fr": "confirmation incomplète", "ar": "تأكيد غير مكتمل"},
    "basis_confirmed": {"fr": "version confirmée", "ar": "نسخة مؤكدة"},
    "basis_corpus_unconfirmed": {"fr": "version du corpus, non confirmée", "ar": "نسخة من المدونة غير مؤكدة"},
    "basis_not_loaded": {"fr": "texte non chargé", "ar": "النص غير محمل"},
    # needs-input questions
    "needs_nature_unknown": {
        "fr": "Quelle est la nature du marché : travaux, fournitures, services ou études ?",
        "ar": "ما هي طبيعة الصفقة: أشغال أم لوازم أم خدمات أم دراسات؟"},
    "needs_category_unknown": {
        "fr": "S'agit-il d'un marché informatique ou télécoms, ou d'un autre marché ?",
        "ar": "هل يتعلق الأمر بصفقة في الإعلامية أو الاتصالات أم بصفقة أخرى؟"},
    "needs_amount_ambiguous": {
        "fr": "Plusieurs montants possibles : indiquez un seul montant toutes taxes comprises, en dinars.",
        "ar": "عدة مبالغ ممكنة: حدد مبلغا واحدا بكل الأداءات بالدينار."},
    "needs_amount_too_precise": {
        "fr": "Le montant a plus de trois décimales : indiquez-le au millime près.",
        "ar": "المبلغ يتجاوز ثلاث خانات عشرية: حدده بالمليم."},
    "needs_target_unknown": {"fr": "Référence inconnue : {reference}. Vérifiez le numéro.",
                             "ar": "مرجع غير معروف: {reference}. تحقق من الرقم."},
    "needs_target_ambiguous": {"fr": "Plusieurs marchés sont cités : lequel voulez-vous ?",
                               "ar": "تم ذكر عدة صفقات: أيها تقصد؟"},
    "needs_target_incomplete": {"fr": "Un lot est cité sans marché : indiquez le numéro du marché.",
                                "ar": "تم ذكر قسط دون صفقة: حدد رقم الصفقة."},
    "needs_target_missing": {"fr": "Indiquez le numéro du marché concerné.",
                             "ar": "حدد رقم الصفقة المعنية."},
    "needs_number_unclear": {
        "fr": "Précisez s'il s'agit d'un marché (« marché 15 ») ou d'un montant (« 15 000 DT »).",
        "ar": "وضّح هل المقصود صفقة (« الصفقة 15 ») أم مبلغ (« 15 000 د.ت »)."},
    "needs_amount_missing": {"fr": "Indiquez le montant estimé du marché, toutes taxes comprises.",
                             "ar": "حدد المبلغ التقديري للصفقة بكل الأداءات."},
    "needs_question_too_long": {"fr": "La question dépasse {max} caractères : raccourcissez-la.",
                                "ar": "السؤال يتجاوز {max} حرفا: اختصره."},
    # remarks
    "remark_nature_from_tender": {
        "fr": "La nature vient de la classification du fichier de suivi : à confirmer.",
        "ar": "الطبيعة مأخوذة من تصنيف ملف المتابعة: تحتاج إلى تأكيد."},
    "remark_nature_from_conversation": {
        "fr": "La nature et la catégorie viennent de la conversation en cours : à confirmer.",
        "ar": "الطبيعة والصنف مأخوذان من المحادثة الجارية: تحتاج إلى تأكيد."},
    "remark_excerpt_other_language": {
        "fr": "L'extrait est dans l'autre langue : la version dans votre langue n'est pas chargée.",
        "ar": "المقتطف بلغة أخرى: النسخة بلغتك غير محملة."},
    "remark_decree_not_loaded": {"fr": "Le décret n'est pas chargé : aucune citation possible.",
                                 "ar": "المرسوم غير محمل: لا يمكن الاستشهاد."},
    "remark_notes_unavailable": {"fr": "Notes explicatives indisponibles.",
                                 "ar": "الملاحظات التوضيحية غير متاحة."},
    "remark_humans_decide": {
        "fr": "Cette réponse prépare la décision : elle ne décide, n'approuve ni ne notifie rien.",
        "ar": "هذا الجواب يحضر القرار: لا يقرر ولا يوافق ولا يبلغ أي شيء."},
    # conflict captions
    "conflict_citation_missing": {
        "fr": "La règle {subject} cite un article absent de la version du texte utilisée.",
        "ar": "القاعدة {subject} تستشهد بفصل غير موجود في نسخة النص المستعملة."},
    "conflict_offer_validity": {
        "fr": "La validité légale et le J120 de AFI diffèrent.", "ar": "الصلوحية القانونية وي120 لدى الوكالة مختلفان."},
    "conflict_nature": {
        "fr": "La nature du marché diffère entre le fichier de suivi et la question.",
        "ar": "طبيعة الصفقة تختلف بين ملف المتابعة والسؤال."},
    # units
    "unit_days": {"fr": "jours", "ar": "أيام"},
    "unit_dinar": {"fr": "DT", "ar": "د.ت"},
}

FIELDS: dict[str, frozenset[str]] = {
    "amount": frozenset({"amount"}), "category": frozenset({"category"}), "procedure": frozenset({"procedure"}),
    "committee_to_confirm": frozenset({"reason"}), "committee_routed": frozenset({"committee"}),
    "invitation": frozenset({"days"}),
    "citation": frozenset({"article", "version", "basis"}), "citation_no_version": frozenset({"article", "basis"}),
    "article": frozenset({"article", "version"}), "search_hit": frozenset({"article", "version"}),
    "tender_status": frozenset({"status"}), "tender_nature": frozenset({"nature"}),
    "tender_j120": frozenset({"date"}), "tender_legal_end": frozenset({"date", "article", "version"}),
    "tender_days_left": frozenset({"days"}), "tender_risk": frozenset({"risk", "qualifier"}),
    "needs_target_unknown": frozenset({"reference"}), "needs_question_too_long": frozenset({"max"}),
    "conflict_citation_missing": frozenset({"subject"}),
}

NBSP = " "  # narrow no-break space as thousands separator
_ARABIC_DIACRITICS = re.compile("[ً-ٰٟـ]")


def text(key: str, lang: str, **fields: object) -> str:
    """The string for `key` in `lang`, with its placeholders filled."""
    return TEXTS[key][lang].format(**fields)


def normalise(value: str) -> str:
    """Lower case; French accents, Arabic diacritics and tatweel removed; alef variants and apostrophes unified."""
    value = unicodedata.normalize("NFD", value.lower())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = _ARABIC_DIACRITICS.sub("", value)
    value = re.sub("[أإآٱ]", "ا", value)
    value = value.replace("ى", "ي").replace("ة", "ه")
    value = re.sub("[’‘ʼ`´]", "'", value)
    return re.sub(r"\s+", " ", value).strip()


def fmt_amount(value: Decimal, lang: str = "fr") -> str:
    """Exact amount: thousands grouped by no-break spaces, decimal comma, millimes only when not zero."""
    if not isinstance(value, Decimal):
        raise TypeError("amounts are Decimal, never float")
    if not value.is_finite():
        raise ValueError("amount must be finite")
    if -value.as_tuple().exponent > 3 and value != value.quantize(Decimal("0.001")):  # type: ignore[operator]
        raise ValueError("amount finer than a millime")
    milli = value.quantize(Decimal("0.001"))
    sign = "-" if milli < 0 else ""
    whole, _, frac = format(abs(milli), "f").partition(".")
    grouped = f"{int(whole):,}".replace(",", NBSP)
    return f"{sign}{grouped}" + (f",{frac}" if frac != "000" else "")


def fmt_date(value: date, lang: str = "fr") -> str:
    """Date as day/month/year (same order in both languages, Latin digits)."""
    return f"{value.day:02d}/{value.month:02d}/{value.year}"
