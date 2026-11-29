"""dalila_conversation free-text texts: the fixed sentences of the free-text assistant, written by code.

One entry per key and per language of `contract.LANGUAGES`. A `{n}`-style hole is filled by code from a tool
output; nothing here states a legal rule, a price or a date, and a refusal never calls a tool (#158's approach).
"""
from typing import Final

FREE_TEXTS: Final[dict[str, dict[str, str]]] = {
    "out_of_scope": {
        "fr": ("Cette question sort du cadre de cet assistant : je vous aide à trouver un terrain dans les zones "
               "industrielles d'AFI, à connaître ses activités autorisées, ses services et les textes qui s'appliquent."),
        "ar": ("هذا السؤال خارج نطاق هذا المساعد : أساعدكم في العثور على أرض في المناطق الصناعية للوكالة، "
               "ومعرفة الأنشطة المسموح بها وخدماتها والنصوص المطبقة."),
        "en": ("This question is outside what this assistant does: I help you find land in AFI's industrial zones "
               "and learn about allowed activities, services and the texts that apply."),
        "de": ("Diese Frage liegt außerhalb dieses Assistenten: Ich helfe bei der Suche nach einem Grundstück in den "
               "Industriezonen der AFI, bei erlaubten Tätigkeiten, Diensten und den geltenden Texten."),
        "tr": ("Bu soru bu asistanın kapsamı dışında: AFI'nin sanayi bölgelerinde arazi bulmanıza, izin verilen "
               "faaliyetleri, hizmetleri ve geçerli metinleri öğrenmenize yardım ederim."),
    },
    "need_governorate": {
        "fr": "Dans quel gouvernorat cherchez-vous ?",
        "ar": "في أي ولاية تبحثون ؟",
        "en": "In which governorate are you looking?",
        "de": "In welchem Gouvernorat suchen Sie?",
        "tr": "Hangi vilayette arıyorsunuz?",
    },
}
