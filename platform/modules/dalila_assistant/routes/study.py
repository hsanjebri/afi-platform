"""Route `study`: points the visitor to the project study PDF of one lot. Code-only words; no PDF is built here.

The lot is the one named in the question, else the focus lot. Its existence is checked with `dalila_tools.lot_sheet`;
the reply carries a `StudyLink` the screens turn into a download the visitor asks for. The PDF speaks fr, ar and en:
any other reply language falls back to fr.
"""
from typing import get_args

from pydantic import BaseModel, ConfigDict

from modules.dalila_assistant.models import Focus, StudyLang, StudyLink
from modules.dalila_assistant.routes.base import RouteCall, RouteContext, RouteResult
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools import contract as tools

STUDY_LANGS: frozenset[str] = frozenset(get_args(StudyLang))
FALLBACK_STUDY_LANG: StudyLang = "fr"


class StudyOutput(BaseModel):
    """The tool's output: the lot whose study can be downloaded, and the PDF language."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    lot_id: int
    lang: StudyLang


READY: dict[Lang, str] = {
    "fr": "L'étude de projet du lot {lot} est prête à télécharger, en PDF. Une personne de l'AFI décide de la suite.",
    "ar": "دراسة المشروع الخاصة بالقطعة {lot} جاهزة للتنزيل بصيغة PDF. يقرر شخص من الوكالة الخطوة التالية.",
    "en": "The project study for lot {lot} is ready to download as a PDF. A person at AFI decides what comes next.",
    "de": "Die Projektstudie für das Grundstück {lot} steht als PDF zum Herunterladen bereit. "
          "Eine Person der AFI entscheidet über das Weitere.",
    "tr": "{lot} numaralı parselin proje çalışması PDF olarak indirilmeye hazır. "
          "Sonraki adıma AFI'den bir kişi karar verir.",
}
NO_LOT: dict[Lang, str] = {
    "fr": "Pour quel lot voulez-vous l'étude de projet ? Indiquez son numéro, par exemple « étude du lot 12 ».",
    "ar": "لأي قطعة تريد دراسة المشروع؟ اذكر رقمها، مثلا « دراسة القطعة 12 ».",
    "en": "Which lot do you want the project study for? Give its number, for example “study for lot 12”.",
    "de": "Für welches Grundstück möchten Sie die Projektstudie? Nennen Sie die Nummer, zum Beispiel "
          "„Studie für Grundstück 12“.",
    "tr": "Proje çalışmasını hangi parsel için istiyorsunuz? Numarasını yazın, örneğin “parsel 12 çalışması”.",
}
UNKNOWN_LOT: dict[Lang, str] = {
    "fr": "Le lot {lot} n'est pas enregistré dans les données publiques de l'AFI. Vérifiez son numéro.",
    "ar": "القطعة {lot} غير مسجلة في البيانات العمومية للوكالة. تحقق من رقمها.",
    "en": "Lot {lot} is not recorded in AFI's public data. Please check its number.",
    "de": "Das Grundstück {lot} ist in den öffentlichen Daten der AFI nicht verzeichnet. Prüfen Sie die Nummer.",
    "tr": "{lot} numaralı parsel AFI'nin kamuya açık verilerinde kayıtlı değil. Numarasını kontrol edin.",
}
UNAVAILABLE: dict[Lang, str] = {
    "fr": "Les données des lots ne sont pas disponibles pour le moment. Réessayez plus tard.",
    "ar": "بيانات القطع غير متاحة حاليا. حاول لاحقا.",
    "en": "The lot data is not available right now. Please try again later.",
    "de": "Die Grundstücksdaten sind derzeit nicht verfügbar. Bitte versuchen Sie es später erneut.",
    "tr": "Parsel verileri şu anda kullanılamıyor. Lütfen daha sonra tekrar deneyin.",
}


def study_lang(language: Lang) -> StudyLang:
    """The PDF language: the reply language when the PDF speaks it, else fr."""
    return language if language in STUDY_LANGS else FALLBACK_STUDY_LANG  # type: ignore[return-value]


def _texts(template: dict[Lang, str], **values) -> dict[Lang, str]:
    return {lang: text.format(**values) for lang, text in template.items()}


class StudyRoute:
    name = "study"
    description_fr = "Télécharger l'étude de projet en PDF d'un lot précis."
    output_model = StudyOutput
    opaque_fields: frozenset[str] = frozenset()
    model_words = False
    prompt_hint: dict[Lang, str] = {
        "fr": "Le visiteur demande l'étude de projet d'un lot.",
        "ar": "يطلب الزائر دراسة المشروع لقطعة.",
        "en": "The visitor asks for the project study of a lot.",
        "de": "Der Besucher fragt nach der Projektstudie eines Grundstücks.",
        "tr": "Ziyaretçi bir parselin proje çalışmasını istiyor.",
    }

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        lot_id = call.lot_ids[0] if call.lot_ids else (ctx.state.focus_lot_ids[0] if ctx.state.focus_lot_ids else None)
        if lot_id is None:
            return RouteResult(outcome="needs_input", code_text=dict(NO_LOT))
        try:
            sheet = tools.lot_sheet(lot_id=lot_id)
        except tools.SubjectNotFound:
            return RouteResult(outcome="needs_input", code_text=_texts(UNKNOWN_LOT, lot=lot_id))
        except (tools.DataNotImported, tools.DataChanged):
            return RouteResult(outcome="unavailable", code_text=dict(UNAVAILABLE))
        lang = study_lang(ctx.language)
        return RouteResult(
            output=StudyOutput(lot_id=lot_id, lang=lang),
            outcome="code_answer",
            code_text=_texts(READY, lot=lot_id),
            focus=Focus(zone_code=sheet.lot.zone_code, lot_ids=[lot_id]),
            study=StudyLink(lot_id=lot_id, lang=lang),
            model_words=False,
        )


DEFINITIONS = {"study": StudyRoute()}
