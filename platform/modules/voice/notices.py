"""voice notices: fixed plain sentences in French and Arabic. They contain no digit: the engine writes no number."""
from modules.language.contract import LanguageCode

NOTICES: dict[str, dict[str, str]] = {
    "consent_required": {
        "fr": "Le consentement vocal n'est pas encore enregistré ; l'audio n'est pas traité.",
        "ar": "لم يتم تسجيل الموافقة الصوتية بعد ؛ لا تتم معالجة الصوت.",
    },
    "session_ended": {
        "fr": "Cette session vocale est terminée ; ouvrez une nouvelle session pour parler à nouveau.",
        "ar": "انتهت هذه الجلسة الصوتية ؛ افتح جلسة جديدة للتحدث من جديد.",
    },
    "too_long": {
        "fr": "L'enregistrement est trop long ; reformulez en une phrase plus courte.",
        "ar": "التسجيل طويل جدا ؛ أعد صياغة طلبك في جملة أقصر.",
    },
    "unsupported_audio": {
        "fr": "Le format audio n'est pas accepté ; l'audio n'a pas été traité.",
        "ar": "صيغة الصوت غير مقبولة ؛ لم تتم معالجة الصوت.",
    },
    "voice_not_allowed": {
        "fr": "La voix n'est pas autorisée pour ce niveau de confidentialité ; utilisez le texte.",
        "ar": "الصوت غير مسموح به لمستوى السرية هذا ؛ استخدم النص.",
    },
    "stt_unavailable": {
        "fr": "La reconnaissance vocale est indisponible ; utilisez le texte.",
        "ar": "خدمة التعرف على الكلام غير متوفرة ؛ استخدم النص.",
    },
    "nothing_heard": {
        "fr": "Je n'ai rien entendu ; pouvez-vous répéter ?",
        "ar": "لم أسمع شيئا ؛ هل يمكنك أن تعيد ؟",
    },
    "responder_failed": {
        "fr": "La réponse n'a pas pu être préparée ; réessayez.",
        "ar": "تعذر إعداد الجواب ؛ أعد المحاولة.",
    },
    "responder_timeout": {
        "fr": "La réponse prend trop de temps ; réessayez.",
        "ar": "الجواب يستغرق وقتا طويلا ؛ أعد المحاولة.",
    },
    "no_voice_for_language": {
        "fr": "Aucune voix n'est configurée pour cette langue ; la réponse est donnée en texte.",
        "ar": "لا يوجد صوت مهيأ لهذه اللغة ؛ الجواب مكتوب.",
    },
    "too_long_to_speak": {
        "fr": "La réponse est trop longue pour être lue à voix haute ; elle est donnée en texte.",
        "ar": "الجواب طويل جدا للقراءة بصوت عال ؛ هو مكتوب.",
    },
    "speech_unavailable": {
        "fr": "La synthèse vocale est indisponible ; la réponse est donnée en texte.",
        "ar": "خدمة تحويل النص إلى كلام غير متوفرة ؛ الجواب مكتوب.",
    },
    "not_spoken": {
        "fr": "Réponse affichée, non lue à voix haute : elle n'a pas pu être vérifiée pour la parole.",
        "ar": "الجواب معروض وغير مقروء بصوت عال ؛ لم يمكن التحقق منه للقراءة الصوتية.",
    },
    "fallback_text": {
        "fr": "L'audio ne fonctionne plus ; continuez par écrit, la saisie et les commandes restent disponibles.",
        "ar": "الصوت لا يعمل ؛ تابع بالكتابة، فالإدخال والأوامر متاحة.",
    },
}

_ARABIC_LANGUAGES = frozenset({"ar", "aeb", "arq", "ayl"})


def notice_language(language: LanguageCode | None, locale: str | None) -> str:
    """"ar" for an Arabic variety (or, when nothing was detected, an Arabic recognition locale); "fr" otherwise."""
    if language is not None:
        return "ar" if language in _ARABIC_LANGUAGES else "fr"
    return "ar" if (locale or "").lower().startswith("ar") else "fr"


def notice_text(code: str, language: str) -> str:
    """The fixed notice in "fr" or "ar"; any other language gets French."""
    entry = NOTICES[code]
    return entry["ar"] if language == "ar" else entry["fr"]
