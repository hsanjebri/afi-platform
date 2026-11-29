"""The words of the guided preparation, fr / ar / en: questions, choices, problems and fixed sentences.
Written once, by hand: no model writes them. Every key holds the three languages (a test checks it)."""
from decimal import Decimal

from modules.proc_legal_assistant.contract import Nature

TEXTS: dict[str, dict[str, str]] = {
    # the question asked for each missing item
    "q_nature": {"fr": "Quelle est la nature du marché ?", "ar": "ما هي طبيعة الصفقة؟",
                 "en": "What is the nature of the contract?"},
    "q_it_marker": {"fr": "S'agit-il d'un achat informatique ou de télécommunications ?",
                    "ar": "هل يتعلق الأمر باقتناء معدات إعلامية أو اتصالات؟",
                    "en": "Is this an IT or telecom purchase?"},
    "q_amount": {"fr": "Quel est le montant estimé du marché, toutes taxes comprises (TTC) ? Ce montant reste confidentiel.",
                 "ar": "ما هو المبلغ التقديري للصفقة بجميع الأداءات؟ يبقى هذا المبلغ سريا.",
                 "en": "What is the estimated amount of the contract, taxes included? This amount stays confidential."},
    "q_quantity_lots": {"fr": "Quelle quantité et combien de lots ?", "ar": "ما هي الكمية وكم عدد الأقساط؟",
                        "en": "What quantity and how many lots?"},
    "q_lots_only": {"fr": "Combien de lots ? (un seul lot : répondez « 1 lot »)",
                    "ar": "كم عدد الأقساط؟ (قسط واحد: أجب « 1 قسط »)",
                    "en": "How many lots? (a single lot: answer \"1 lot\")"},
    "q_delivery_date": {"fr": "Quelle est la date de livraison souhaitée (jj/mm/aaaa) ?",
                        "ar": "ما هو تاريخ التسليم المرغوب فيه (يوم/شهر/سنة)؟",
                        "en": "What is the wished delivery date (dd/mm/yyyy)?"},
    "q_planned_opening": {"fr": "Quelle est la date prévue pour l'ouverture des plis (jj/mm/aaaa) ?",
                          "ar": "ما هو التاريخ المقرر لفتح العروض (يوم/شهر/سنة)؟",
                          "en": "What is the planned date for opening the offers (dd/mm/yyyy)?"},
    "q_budget_line": {"fr": "Quelle est la ligne budgétaire prévue ?", "ar": "ما هو بند الميزانية المقرر؟",
                      "en": "Which budget line is planned?"},
    "q_in_plan": {"fr": "Cet achat est-il inscrit au plan annuel ?", "ar": "هل هذا الاقتناء مدرج في المخطط السنوي؟",
                  "en": "Is this purchase in the annual plan?"},
    # choices
    "choice_works": {"fr": "Travaux", "ar": "أشغال", "en": "Works"},
    "choice_supplies": {"fr": "Fournitures", "ar": "تزويد", "en": "Supplies"},
    "choice_services": {"fr": "Services", "ar": "خدمات", "en": "Services"},
    "choice_studies": {"fr": "Études", "ar": "دراسات", "en": "Studies"},
    "choice_yes": {"fr": "Oui", "ar": "نعم", "en": "Yes"},
    "choice_no": {"fr": "Non", "ar": "لا", "en": "No"},
    "choice_it": {"fr": "Informatique ou télécoms", "ar": "إعلامية أو اتصالات", "en": "IT or telecom"},
    "choice_non_it": {"fr": "Autre (non informatique)", "ar": "أخرى (غير إعلامية)", "en": "Other (non IT)"},
    "choice_skip": {"fr": "Je ne sais pas", "ar": "لا أعرف", "en": "I don't know"},
    # why the previous answer could not be used
    "p_unreadable": {"fr": "Je n'ai pas pu lire cette réponse.", "ar": "تعذرت قراءة هذا الجواب.",
                     "en": "I could not read that answer."},
    "p_amount_ambiguous": {"fr": "Ce montant peut se lire de deux façons : écrivez-le sans séparateur ambigu.",
                           "ar": "يمكن قراءة هذا المبلغ بطريقتين: اكتبه دون فاصل ملتبس.",
                           "en": "This amount can be read two ways: write it without an ambiguous separator."},
    "p_amount_too_precise": {"fr": "Le montant ne peut pas avoir plus de trois décimales (millimes).",
                             "ar": "لا يمكن أن يتجاوز المبلغ ثلاث خانات عشرية (مليمات).",
                             "en": "The amount cannot have more than three decimals (millimes)."},
    "p_amount_not_positive": {"fr": "Le montant doit être supérieur à zéro.", "ar": "يجب أن يكون المبلغ أكبر من الصفر.",
                              "en": "The amount must be greater than zero."},
    "p_date_in_past": {"fr": "Cette date est déjà passée.", "ar": "هذا التاريخ قد مضى.",
                       "en": "This date is already past."},
    "p_delivery_before_opening": {"fr": "La livraison doit avoir lieu après l'ouverture des plis.",
                                  "ar": "يجب أن يكون التسليم بعد فتح العروض.",
                                  "en": "Delivery must come after the opening of the offers."},
    # sentences
    "s_plan_found": {"fr": "Plan annuel : la ligne n° {plan_n} (« {plan_label} ») correspond à cet achat.",
                     "ar": "المخطط السنوي: السطر عدد {plan_n} («{plan_label}») يطابق هذا الاقتناء.",
                     "en": "Annual plan: line {plan_n} (\"{plan_label}\") matches this purchase."},
    "s_plan_not_found": {"fr": "Plan annuel : aucune ligne ne correspond à cet achat.",
                         "ar": "المخطط السنوي: لا يوجد سطر يطابق هذا الاقتناء.",
                         "en": "Annual plan: no line matches this purchase."},
    "s_plan_to_decide": {"fr": "Plan annuel : plusieurs lignes sont proches ; une personne doit trancher.",
                         "ar": "المخطط السنوي: عدة أسطر متقاربة؛ على شخص أن يحسم.",
                         "en": "Annual plan: several lines are close; a person must decide."},
    "s_plan_not_loaded": {"fr": "Plan annuel : le plan n'est pas chargé, la vérification est à confirmer.",
                          "ar": "المخطط السنوي: المخطط غير محمل، والتحقق يبقى للتأكيد.",
                          "en": "Annual plan: the plan is not loaded, the check is to be confirmed."},
    "s_plan_contradiction": {"fr": "Vous avez répondu « {declared} » à la question du plan annuel ; la vérification dit : {found}.",
                             "ar": "أجبتم بـ «{declared}» عن سؤال المخطط السنوي؛ والتحقق يقول: {found}.",
                             "en": "You answered \"{declared}\" to the annual plan question; the check says: {found}."},
    "plan_found": {"fr": "ligne trouvée", "ar": "تم العثور على سطر", "en": "line found"},
    "plan_not_found": {"fr": "aucune ligne trouvée", "ar": "لم يعثر على أي سطر", "en": "no line found"},
    "s_skipped": {"fr": "Informations non renseignées : {items}.", "ar": "معلومات غير مدلى بها: {items}.",
                  "en": "Information not given: {items}."},
    "s_closing_next": {"fr": "Étape suivante : la vérification du dossier de consultation (#59).",
                       "ar": "الخطوة الموالية: التحقق من ملف الاستشارة (#59).",
                       "en": "Next step: the check of the tender file (#59)."},
    "s_closing_human": {"fr": "Rassed prépare ; le lancement, la publication et l'attribution sont des décisions humaines.",
                        "ar": "راصد يحضّر؛ أما الإطلاق والنشر والإسناد فقرارات بشرية.",
                        "en": "Rassed prepares; launching, publishing and awarding are human decisions."},
    # documents to prepare
    "doc_avis_appel_offres": {"fr": "Avis d'appel d'offres", "ar": "إعلام بطلب العروض", "en": "Tender notice"},
    "doc_cahier_clauses_administratives": {"fr": "Cahier des clauses administratives", "ar": "كراس الشروط الإدارية",
                                           "en": "Administrative specifications"},
    "doc_cahier_clauses_techniques": {"fr": "Cahier des clauses techniques", "ar": "كراس الشروط الفنية",
                                      "en": "Technical specifications"},
    "doc_bordereau_prix_detail_estimatif": {"fr": "Bordereau des prix et détail estimatif",
                                            "ar": "جدول الأسعار والتقدير التفصيلي", "en": "Price schedule and bill of quantities"},
    "doc_termes_de_reference": {"fr": "Termes de référence", "ar": "الشروط المرجعية", "en": "Terms of reference"},
    "doc_estimation_confidentielle": {"fr": "Estimation confidentielle", "ar": "التقدير السري",
                                      "en": "Confidential estimate"},
    "doc_inscription_plan_previsionnel": {"fr": "Inscription au plan prévisionnel", "ar": "الإدراج بالمخطط التقديري",
                                          "en": "Entry in the forecast plan"},
    "doc_engagement_credit_ligne_budgetaire": {"fr": "Engagement de crédit sur la ligne budgétaire",
                                               "ar": "التزام الاعتمادات ببند الميزانية", "en": "Credit commitment on the budget line"},
}

ITEM_NAME = {  # the items listed in the "not given" sentence
    "quantity_lots": {"fr": "quantité et lots", "ar": "الكمية والأقساط", "en": "quantity and lots"},
    "delivery_date": {"fr": "date de livraison", "ar": "تاريخ التسليم", "en": "delivery date"},
    "planned_opening": {"fr": "ouverture prévue", "ar": "الفتح المقرر", "en": "planned opening"},
    "budget_line": {"fr": "ligne budgétaire", "ar": "بند الميزانية", "en": "budget line"},
    "in_plan": {"fr": "inscription au plan", "ar": "الإدراج بالمخطط", "en": "entry in the plan"},
}


def t(key: str, lang: str, **fields: object) -> str:
    """The text for `key` in `lang`, placeholders filled."""
    return TEXTS[key][lang].format(**fields)


def nature_name(nature: Nature, lang: str) -> str:
    return TEXTS[f"choice_{nature}"][lang]


def doc_title(doc: str, lang: str) -> str:
    """The title of a catalogue document; an id without a text is shown as its id (never invented)."""
    entry = TEXTS.get(f"doc_{doc}")
    return entry[lang] if entry else doc


def skipped_text(items: list[str], lang: str) -> str:
    return t("s_skipped", lang, items=", ".join(ITEM_NAME[i][lang] for i in items if i in ITEM_NAME))


def money(value: Decimal) -> str:  # for tests of the exact value only; sentences quote it through the legal assistant
    return format(value, "f")
