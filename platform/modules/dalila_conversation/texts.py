"""dalila_conversation texts: every word the visitor reads outside the model's one-sentence introduction.

Written here in French, Arabic, English, German and Turkish, digit-free when the agent contract validates them (`DALILA_TEXTS`), and
filled by code (`{n}`, the candidate count) elsewhere. Nothing here states a price, a date or a legal rule.
"""
from typing import Final

# The keys of `agent.contract.TEXT_KEYS`: what the skeleton may need, never shown as the visitor's answer alone.
DALILA_TEXTS: Final[dict[str, dict[str, str]]] = {
    "fallback_header": {
        "fr": "Je n'ai pas pu rédiger une phrase fiable. Voici les lots calculés par le code :",
        "ar": "تعذّر عليّ صياغة جملة موثوقة. هذه هي القطع المحسوبة آليا :",
        "en": "I could not write a reliable sentence. Here are the lots computed by the code:",
        "de": "Ich konnte keinen verlässlichen Satz formulieren. Hier sind die vom Code berechneten Grundstücke:",
        "tr": "Güvenilir bir cümle yazamadım. İşte kod tarafından hesaplanan parseller:",
    },
    "needs_input": {
        "fr": "Il manque une information pour classer les lots.",
        "ar": "تنقص معلومة لترتيب القطع.",
        "en": "A piece of information is missing to rank the lots.",
        "de": "Zum Einstufen der Grundstücke fehlt eine Angabe.",
        "tr": "Parselleri sıralamak için bir bilgi eksik.",
    },
    "unavailable": {
        "fr": "Le service de réponse est momentanément indisponible.",
        "ar": "خدمة الإجابة غير متاحة مؤقتا.",
        "en": "The answer service is temporarily unavailable.",
        "de": "Der Antwortdienst ist vorübergehend nicht verfügbar.",
        "tr": "Yanıt hizmeti geçici olarak kullanılamıyor.",
    },
    "tool_failed": {
        "fr": "Les données des zones sont indisponibles : le classement n'a pas pu être calculé.",
        "ar": "بيانات المناطق غير متاحة : تعذّر حساب الترتيب.",
        "en": "The zone data is unavailable: the ranking could not be computed.",
        "de": "Die Zonendaten sind nicht verfügbar: Die Rangfolge konnte nicht berechnet werden.",
        "tr": "Bölge verileri kullanılamıyor: sıralama hesaplanamadı.",
    },
    "refused": {
        "fr": "Cette demande ne peut pas être traitée dans les conditions actuelles.",
        "ar": "لا يمكن معالجة هذا الطلب في الظروف الحالية.",
        "en": "This request cannot be processed under the current conditions.",
        "de": "Diese Anfrage kann unter den aktuellen Bedingungen nicht bearbeitet werden.",
        "tr": "Bu istek mevcut koşullarda işleme alınamaz.",
    },
    "fact_label": {
        "fr": "Élément",
        "ar": "العنصر",
        "en": "Item",
        "de": "Element",
        "tr": "Öğe",
    },
}

# The question the agent is asked at the ranking step: code-written, no digit, the visitor's text is not sent.
RANK_QUESTION: Final[dict[str, str]] = {
    "fr": "Classe les lots de cette zone pour la surface demandée.",
    "ar": "رتّب قطع هذه المنطقة حسب المساحة المطلوبة.",
    "en": "Rank the lots of this zone for the requested area.",
    "de": "Ordne die Grundstücke dieser Zone nach der gewünschten Fläche.",
    "tr": "Bu bölgenin parsellerini istenen alana göre sırala.",
}

TEXTS: Final[dict[str, dict[str, str]]] = {
    "question_governorate": {
        "fr": "Dans quel gouvernorat cherchez-vous un terrain ?",
        "ar": "في أي ولاية تبحث عن أرض ؟",
        "en": "In which governorate are you looking for land?",
        "de": "In welchem Gouvernorat suchen Sie ein Grundstück?",
        "tr": "Hangi vilayette arazi arıyorsunuz?",
    },
    "question_sector": {
        "fr": "Quel est le secteur d'activité de votre projet ?",
        "ar": "ما هو قطاع نشاط مشروعك ؟",
        "en": "What is the business sector of your project?",
        "de": "In welcher Branche ist Ihr Projekt tätig?",
        "tr": "Projenizin faaliyet sektörü nedir?",
    },
    "question_zone": {
        "fr": "Dans quelle zone industrielle ?",
        "ar": "في أي منطقة صناعية ؟",
        "en": "In which industrial zone?",
        "de": "In welcher Industriezone?",
        "tr": "Hangi sanayi bölgesinde?",
    },
    "question_area": {
        "fr": "Quelle surface vous faut-il ? Indiquez un seul nombre entier.",
        "ar": "ما هي المساحة التي تحتاجونها ؟ اذكروا عددا صحيحا واحدا.",
        "en": "What area do you need? Give a single whole number.",
        "de": "Welche Fläche benötigen Sie? Geben Sie eine einzige ganze Zahl an.",
        "tr": "Ne kadar alana ihtiyacınız var? Tek bir tam sayı yazın.",
    },
    "restate_area": {
        "fr": "Je n'ai pas compris la surface : indiquez un seul nombre entier, sans virgule ni hectare.",
        "ar": "لم أفهم المساحة : اذكروا عددا صحيحا واحدا دون فاصلة ولا هكتار.",
        "en": "I did not understand the area: give a single whole number, without a comma or hectare.",
        "de": "Ich habe die Fläche nicht verstanden: Geben Sie eine einzige ganze Zahl an, ohne Komma und ohne Hektar.",
        "tr": "Alanı anlayamadım: virgülsüz ve hektarsız, tek bir tam sayı yazın.",
    },
    "ambiguous": {
        "fr": "Plusieurs choix correspondent à votre message. Lequel voulez-vous ?",
        "ar": "أكثر من اختيار يوافق رسالتك. أيّها تقصد؟",
        "en": "Several choices match your message. Which one do you mean?",
        "de": "Mehrere Auswahlmöglichkeiten passen zu Ihrer Nachricht. Welche meinen Sie?",
        "tr": "Mesajınıza birden fazla seçenek uyuyor. Hangisini kastediyorsunuz?",
    },
    "restate_choice": {
        "fr": "Choisissez une option parmi les boutons proposés.",
        "ar": "اختاروا أحد الخيارات المعروضة.",
        "en": "Choose one of the buttons offered.",
        "de": "Wählen Sie eine der angebotenen Schaltflächen.",
        "tr": "Sunulan düğmelerden birini seçin.",
    },
    "none_found": {
        "fr": "Aucun lot ne correspond à cette zone et à cette surface. Élargissez la zone ou recommencez.",
        "ar": "لا توجد أي قطعة مطابقة لهذه المنطقة وهذه المساحة. وسّعوا المنطقة أو ابدأوا من جديد.",
        "en": "No lot matches this zone and this area. Widen the zone or start again.",
        "de": "Kein Grundstück passt zu dieser Zone und dieser Fläche. Erweitern Sie die Zone oder beginnen Sie neu.",
        "tr": "Bu bölge ve bu alanla eşleşen parsel yok. Bölgeyi genişletin veya yeniden başlayın.",
    },
    "fewer_than_three": {
        "fr": "Seuls {n} lots correspondent à votre demande.",
        "ar": "لا توجد سوى {n} قطع مطابقة لطلبكم.",
        "en": "Only {n} lots match your request.",
        "de": "Nur {n} Grundstücke passen zu Ihrer Anfrage.",
        "tr": "İsteğinize yalnızca {n} parsel uyuyor.",
    },
    # the count-specific forms of "fewer_than_three" (Arabic agreement; singular): `render.code_text` picks
    # `<key>_<n>` when it exists
    "fewer_than_three_1": {
        "fr": "Seul 1 lot correspond à votre demande.",
        "ar": "لا توجد سوى قطعة واحدة مطابقة لطلبكم.",
        "en": "Only 1 lot matches your request.",
        "de": "Nur 1 Grundstück passt zu Ihrer Anfrage.",
        "tr": "İsteğinize yalnızca 1 parsel uyuyor.",
    },
    "fewer_than_three_2": {
        "fr": "Seuls 2 lots correspondent à votre demande.",
        "ar": "لا توجد سوى قطعتين مطابقتين لطلبكم.",
        "en": "Only 2 lots match your request.",
        "de": "Nur 2 Grundstücke passen zu Ihrer Anfrage.",
        "tr": "İsteğinize yalnızca 2 parsel uyuyor.",
    },
    "intro_fallback": {
        "fr": "Voici les lots les plus proches de votre demande, calculés par le code.",
        "ar": "هذه هي القطع الأقرب إلى طلبكم، محسوبة آليا.",
        "en": "Here are the lots closest to your request, computed by the code.",
        "de": "Hier sind die Grundstücke, die Ihrer Anfrage am nächsten kommen, vom Code berechnet.",
        "tr": "İşte isteğinize en yakın parseller, kod tarafından hesaplandı.",
    },
    "done": {
        "fr": "Votre préférence est enregistrée. Aucune réservation n'est faite : une personne de l'AFI décide.",
        "ar": "تم تسجيل اختياركم. لا يتم أي حجز : شخص من الوكالة يقرّر.",
        "en": "Your preference is saved. Nothing is reserved: a person at AFI decides.",
        "de": "Ihre Präferenz ist gespeichert. Es wird nichts reserviert: Eine Person bei der AFI entscheidet.",
        "tr": "Tercihiniz kaydedildi. Hiçbir rezervasyon yapılmaz: AFI'de bir kişi karar verir.",
    },
}
