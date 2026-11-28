"""Every string the assistant shows, written by code in French, Arabic and English as str.format templates.

`FIELDS[key]` lists the placeholders a template may use; a test keeps the two in step."""
import re
import unicodedata
from datetime import date
from decimal import Decimal

LANGS = ("fr", "ar", "en")

TEXTS: dict[str, dict[str, str]] = {
    # sentences
    "amount": {"fr": "Montant retenu : {amount} DT toutes taxes comprises.",
               "ar": "المبلغ المعتمد: {amount} د.ت بكل الأداءات.",
        "en": "Amount used: {amount} TND, all taxes included."},
    "category": {"fr": "Catégorie retenue : {category}.",
                 "ar": "الصنف المعتمد: {category}.",
        "en": "Category used: {category}."},
    "procedure": {"fr": "Procédure : {procedure}.", "ar": "المسطرة: {procedure}.",
                  "en": "Procedure: {procedure}."},
    "procedure_simplified": {"fr": "procédure simplifiée", "ar": "المسطرة المبسطة",
                             "en": "simplified procedure"},
    "procedure_on_bound": {"fr": "montant sur une borne : procédure à confirmer par une personne",
                           "ar": "المبلغ على الحد: المسطرة تؤكدها جهة بشرية",
        "en": "amount on a threshold: procedure to be confirmed by a person"},
    "procedure_undetermined": {"fr": "procédure non fixée par le catalogue pour ce montant : à confirmer",
                               "ar": "المسطرة غير محددة في الدليل لهذا المبلغ: تحتاج إلى تأكيد",
        "en": "procedure not set by the catalogue for this amount: to be confirmed"},
    "committee_to_confirm": {"fr": "Commission compétente : à confirmer ({reason}).",
                             "ar": "اللجنة المختصة: تحتاج إلى تأكيد ({reason}).",
        "en": "Competent committee: to be confirmed ({reason})."},
    "committee_routed": {"fr": "Commission compétente : {committee}.", "ar": "اللجنة المختصة: {committee}.",
                         "en": "Competent committee: {committee}."},
    "committee_reason_no_routing_rule_for_stage": {
        "fr": "aucune règle d'orientation pour cette étape", "ar": "لا توجد قاعدة توجيه لهذه المرحلة",
        "en": "no routing rule for this stage"},
    "committee_reason_no_matching_route": {
        "fr": "aucune règle ne correspond au dossier", "ar": "لا توجد قاعدة تنطبق على الملف",
        "en": "no rule matches the file"},
    "committee_reason_ambiguous_routes": {
        "fr": "plusieurs commissions possibles", "ar": "عدة لجان ممكنة",
        "en": "several committees possible"},
    "committee_reason_routing_rule_not_confirmed": {
        "fr": "règle d'orientation non confirmée", "ar": "قاعدة التوجيه غير مؤكدة",
        "en": "routing rule not confirmed"},
    "committee_reason_unknown": {"fr": "motif non précisé", "ar": "السبب غير محدد",
                                 "en": "reason not specified"},
    "invitation": {"fr": "Convocation des membres au moins {days} jours ouvrables avant l'ouverture des plis.",
                   "ar": "استدعاء الأعضاء قبل فتح العروض بما لا يقل عن {days} أيام عمل.",
        "en": "Members to be convened at least {days} working days before the offers are opened."},
    "citation": {"fr": "Article {article}, version {version} ({basis}).",
                 "ar": "الفصل {article}، النسخة {version} ({basis}).",
        "en": "Article {article}, version {version} ({basis})."},
    "citation_no_version": {"fr": "Article {article} ({basis}).", "ar": "الفصل {article} ({basis}).",
                            "en": "Article {article} ({basis})."},
    "article": {"fr": "Article {article}, version {version} en vigueur.",
                "ar": "الفصل {article}، النسخة {version} السارية.",
        "en": "Article {article}, version {version} in force."},
    "article_not_found": {"fr": "Article introuvable dans la version en vigueur.",
                          "ar": "الفصل غير موجود في النسخة السارية.",
        "en": "Article not found in the version in force."},
    "search_hit": {"fr": "Passage proche : article {article}, version {version}.",
                   "ar": "مقطع قريب: الفصل {article}، النسخة {version}.",
        "en": "Close passage: article {article}, version {version}."},
    "search_unavailable": {"fr": "Recherche juridique indisponible.", "ar": "البحث القانوني غير متاح.",
                           "en": "Legal search unavailable."},
    "search_empty": {"fr": "Aucun passage trouvé.", "ar": "لم يتم العثور على أي مقطع.",
                     "en": "No passage found."},
    "tender_status": {"fr": "Statut du marché : {status}.", "ar": "حالة الصفقة: {status}.",
                      "en": "Tender status: {status}."},
    "tender_nature": {"fr": "Nature du marché : {nature}.", "ar": "طبيعة الصفقة: {nature}.",
                      "en": "Tender nature: {nature}."},
    "tender_j120": {"fr": "Fin de validité contractuelle des offres (J120) : {date}.",
                    "ar": "نهاية صلوحية العروض تعاقديا (ي120): {date}.",
        "en": "End of contractual validity of the offers (J120): {date}."},
    "tender_legal_end": {"fr": "Fin de validité légale des offres : {date} (article {article}, version {version}).",
                         "ar": "نهاية الصلوحية القانونية للعروض: {date} (الفصل {article}، النسخة {version}).",
        "en": "End of legal validity of the offers: {date} (article {article}, version {version})."},
    "tender_legal_end_to_confirm": {"fr": "Fin de validité légale des offres : à confirmer.",
                                    "ar": "نهاية الصلوحية القانونية للعروض: تحتاج إلى تأكيد.",
        "en": "End of legal validity of the offers: to be confirmed."},
    "tender_days_left": {"fr": "Jours restants avant la fin de validité : {days}.",
                         "ar": "الأيام المتبقية قبل نهاية الصلوحية: {days}.",
        "en": "Days left before the end of validity: {days}."},
    "tender_risk": {"fr": "Risque d'expiration des offres : {risk} ({qualifier}).",
                    "ar": "خطر انتهاء صلوحية العروض: {risk} ({qualifier}).",
        "en": "Risk of the offers expiring: {risk} ({qualifier})."},
    "tender_risk_unscored": {"fr": "Risque d'expiration des offres : non calculé.",
                             "ar": "خطر انتهاء صلوحية العروض: غير محسوب.",
        "en": "Risk of the offers expiring: not computed."},
    "qualifier_simulated": {"fr": "simulé", "ar": "محاكاة",
                            "en": "simulated"},
    "qualifier_observed": {"fr": "constaté", "ar": "معاين",
                           "en": "observed"},
    # tender status names (one per TenderStatus value)
    "tender_status_not_launched": {"fr": "non lancé", "ar": "لم تنطلق",
                                   "en": "not launched"},
    "tender_status_published": {"fr": "publié", "ar": "منشورة",
                                "en": "published"},
    "tender_status_opened": {"fr": "offres ouvertes", "ar": "العروض مفتوحة",
                             "en": "offers opened"},
    "tender_status_under_evaluation": {"fr": "en évaluation", "ar": "قيد التقييم",
                                       "en": "under evaluation"},
    "tender_status_evaluated": {"fr": "évalué", "ar": "تم تقييمها",
                                "en": "evaluated"},
    "tender_status_at_commission": {"fr": "en commission", "ar": "لدى اللجنة",
                                    "en": "at the committee"},
    "tender_status_approved_waiting_signature": {"fr": "approuvé, en attente de signature",
                                                 "ar": "تمت الموافقة، في انتظار الإمضاء",
        "en": "approved, awaiting signature"},
    "tender_status_signed": {"fr": "signé", "ar": "ممضاة",
                             "en": "signed"},
    "tender_status_unsuccessful": {"fr": "infructueux", "ar": "غير مجدية",
                                   "en": "unsuccessful"},
    "tender_status_unknown": {"fr": "statut non reconnu", "ar": "حالة غير معروفة",
                              "en": "status not recognised"},
    # names
    "nature_works": {"fr": "travaux", "ar": "أشغال",
                     "en": "works"},
    "nature_supplies": {"fr": "fournitures", "ar": "لوازم",
                        "en": "supplies"},
    "nature_services": {"fr": "services", "ar": "خدمات",
                        "en": "services"},
    "nature_studies": {"fr": "études", "ar": "دراسات",
                       "en": "studies"},
    "category_works": {"fr": "travaux", "ar": "أشغال",
                       "en": "works"},
    "category_it_telecom_studies_and_supplies": {
        "fr": "études et fournitures informatiques et télécoms", "ar": "دراسات ولوازم الإعلامية والاتصالات",
        "en": "IT and telecom studies and supplies"},
    "category_other_supplies_and_services": {
        "fr": "autres fournitures et services", "ar": "لوازم وخدمات أخرى",
        "en": "other supplies and services"},
    "category_other_studies": {"fr": "autres études", "ar": "دراسات أخرى",
                               "en": "other studies"},
    # status clauses and bases
    "status_to_confirm": {"fr": "Règle non confirmée : aucune confirmation enregistrée.",
                          "ar": "قاعدة غير مؤكدة: لا يوجد تأكيد مسجل.",
        "en": "Rule not confirmed: no confirmation recorded."},
    "status_inactive": {"fr": "Règle inactive.", "ar": "قاعدة غير مفعلة.",
                        "en": "Rule inactive."},
    "status_missing_confirmation": {"fr": "aucune confirmation enregistrée", "ar": "لا يوجد تأكيد مسجل",
                                    "en": "no confirmation recorded"},
    "status_missing_article": {"fr": "article absent du texte chargé", "ar": "الفصل غير موجود في النص المحمل",
                               "en": "article missing from the loaded text"},
    "status_missing_fictitious": {"fr": "texte fictif : ne peut pas confirmer", "ar": "نص وهمي: لا يمكنه التأكيد",
                                  "en": "fictitious text: cannot confirm"},
    "status_missing_other": {"fr": "confirmation incomplète", "ar": "تأكيد غير مكتمل",
                             "en": "incomplete confirmation"},
    "basis_confirmed": {"fr": "version confirmée", "ar": "نسخة مؤكدة",
                        "en": "confirmed version"},
    "basis_corpus_unconfirmed": {"fr": "version du corpus, non confirmée", "ar": "نسخة من المدونة غير مؤكدة",
                                 "en": "corpus version, not confirmed"},
    "basis_not_loaded": {"fr": "texte non chargé", "ar": "النص غير محمل",
                         "en": "text not loaded"},
    # needs-input questions
    "needs_nature_unknown": {
        "fr": "Quelle est la nature du marché : travaux, fournitures, services ou études ?",
        "ar": "ما هي طبيعة الصفقة: أشغال أم لوازم أم خدمات أم دراسات؟",
        "en": "What is the nature of the tender: works, supplies, services or studies?"},
    "needs_category_unknown": {
        "fr": "S'agit-il d'un marché informatique ou télécoms, ou d'un autre marché ?",
        "ar": "هل يتعلق الأمر بصفقة في الإعلامية أو الاتصالات أم بصفقة أخرى؟",
        "en": "Is it an IT or telecom tender, or another kind of tender?"},
    "needs_amount_ambiguous": {
        "fr": "Plusieurs montants possibles : indiquez un seul montant toutes taxes comprises, en dinars.",
        "ar": "عدة مبالغ ممكنة: حدد مبلغا واحدا بكل الأداءات بالدينار.",
        "en": "Several amounts are possible: give a single amount, all taxes included, in dinars."},
    "needs_amount_too_precise": {
        "fr": "Le montant a plus de trois décimales : indiquez-le au millime près.",
        "ar": "المبلغ يتجاوز ثلاث خانات عشرية: حدده بالمليم.",
        "en": "The amount has more than three decimals: give it to the nearest millime."},
    "needs_target_unknown": {"fr": "Référence inconnue : {reference}. Vérifiez le numéro.",
                             "ar": "مرجع غير معروف: {reference}. تحقق من الرقم.",
        "en": "Unknown reference: {reference}. Check the number."},
    "needs_target_ambiguous": {"fr": "Plusieurs marchés sont cités : lequel voulez-vous ?",
                               "ar": "تم ذكر عدة صفقات: أيها تقصد؟",
        "en": "Several tenders are mentioned: which one do you mean?"},
    "needs_target_incomplete": {"fr": "Un lot est cité sans marché : indiquez le numéro du marché.",
                                "ar": "تم ذكر قسط دون صفقة: حدد رقم الصفقة.",
        "en": "A lot is mentioned without a tender: give the tender number."},
    "needs_target_missing": {"fr": "Indiquez le numéro du marché concerné.",
                             "ar": "حدد رقم الصفقة المعنية.",
        "en": "Give the number of the tender concerned."},
    "needs_number_unclear": {
        "fr": "Précisez s'il s'agit d'un marché (« marché 15 ») ou d'un montant (« 15 000 DT »).",
        "ar": "وضّح هل المقصود صفقة (« الصفقة 15 ») أم مبلغ (« 15 000 د.ت »).",
        "en": "Say whether it is a tender (“tender 15”) or an amount (“15,000 TND”)."},
    "needs_amount_missing": {"fr": "Indiquez le montant estimé du marché, toutes taxes comprises.",
                             "ar": "حدد المبلغ التقديري للصفقة بكل الأداءات.",
        "en": "Give the estimated amount of the tender, all taxes included."},
    "needs_question_too_long": {"fr": "La question dépasse {max} caractères : raccourcissez-la.",
                                "ar": "السؤال يتجاوز {max} حرفا: اختصره.",
        "en": "The question is longer than {max} characters: shorten it."},
    # remarks
    "remark_nature_from_tender": {
        "fr": "La nature vient de la classification du fichier de suivi : à confirmer.",
        "ar": "الطبيعة مأخوذة من تصنيف ملف المتابعة: تحتاج إلى تأكيد.",
        "en": "The nature comes from the tracking file's classification: to be confirmed."},
    "remark_nature_from_conversation": {
        "fr": "La nature et la catégorie viennent de la conversation en cours : à confirmer.",
        "ar": "الطبيعة والصنف مأخوذان من المحادثة الجارية: تحتاج إلى تأكيد.",
        "en": "The nature and the category come from the current conversation: to be confirmed."},
    "remark_excerpt_other_language": {
        "fr": "L'extrait est dans l'autre langue : la version dans votre langue n'est pas chargée.",
        "ar": "المقتطف بلغة أخرى: النسخة بلغتك غير محملة.",
        "en": "The excerpt is quoted in the language of the official text, which has no English version."},
    "remark_decree_not_loaded": {"fr": "Le décret n'est pas chargé : aucune citation possible.",
                                 "ar": "المرسوم غير محمل: لا يمكن الاستشهاد.",
        "en": "The decree is not loaded: no citation possible."},
    "remark_notes_unavailable": {"fr": "Notes explicatives indisponibles.",
                                 "ar": "الملاحظات التوضيحية غير متاحة.",
        "en": "Explanatory notes unavailable."},
    "remark_humans_decide": {
        "fr": "Cette réponse prépare la décision : elle ne décide, n'approuve ni ne notifie rien.",
        "ar": "هذا الجواب يحضر القرار: لا يقرر ولا يوافق ولا يبلغ أي شيء.",
        "en": "This answer prepares the decision: it does not decide, approve or notify anything."},
    # conflict captions
    "conflict_citation_missing": {
        "fr": "La règle {subject} cite un article absent de la version du texte utilisée.",
        "ar": "القاعدة {subject} تستشهد بفصل غير موجود في نسخة النص المستعملة.",
        "en": "Rule {subject} cites an article missing from the version of the text in use."},
    "conflict_offer_validity": {
        "fr": "La validité légale et le J120 de AFI diffèrent.", "ar": "الصلوحية القانونية وي120 لدى الوكالة مختلفان.",
        "en": "The legal validity and AFI's J120 differ."},
    "conflict_nature": {
        "fr": "La nature du marché diffère entre le fichier de suivi et la question.",
        "ar": "طبيعة الصفقة تختلف بين ملف المتابعة والسؤال.",
        "en": "The tender nature differs between the tracking file and the question."},
    # units
    "unit_days": {"fr": "jours", "ar": "أيام",
                  "en": "days"},
    "unit_dinar": {"fr": "DT", "ar": "د.ت",
                   "en": "TND"},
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
    """Exact amount, millimes only when not zero. fr and ar: no-break space thousands, decimal comma; en: comma thousands, decimal point."""
    if not isinstance(value, Decimal):
        raise TypeError("amounts are Decimal, never float")
    if not value.is_finite():
        raise ValueError("amount must be finite")
    if -value.as_tuple().exponent > 3 and value != value.quantize(Decimal("0.001")):  # type: ignore[operator]
        raise ValueError("amount finer than a millime")
    milli = value.quantize(Decimal("0.001"))
    sign = "-" if milli < 0 else ""
    whole, _, frac = format(abs(milli), "f").partition(".")
    if lang == "en":
        return f"{sign}{int(whole):,}" + (f".{frac}" if frac != "000" else "")
    grouped = f"{int(whole):,}".replace(",", NBSP)
    return f"{sign}{grouped}" + (f",{frac}" if frac != "000" else "")


def fmt_date(value: date, lang: str = "fr") -> str:
    """Date as day/month/year (same order in every language, Latin digits)."""
    return f"{value.day:02d}/{value.month:02d}/{value.year}"
