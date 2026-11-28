"""The answer built by code from a tool output: used whenever a model reply is rejected, a model is not
available, or a draft is refused. Same facts, no model words."""
from modules.agent.contract import Fact
from modules.proc_assistant.labels import lang_of
from modules.proc_assistant.tools import BriefingLine, BriefingOutput

TEXTS: dict[str, dict[str, str]] = {
    "fallback": {
        "fr": "Voici la réponse établie par le code à partir des données des marchés.",
        "ar": "هذا هو الجواب الذي أعده النظام آليا انطلاقا من بيانات الصفقات.",
        "en": "Here is the answer established by the code from the tender data.",
    },
    "no_model": {
        "fr": "Pas de modèle local disponible ; voici les marchés à risque établis par le code.",
        "ar": "لا يوجد نموذج محلي متاح ؛ هذه هي الصفقات المعرضة للخطر كما أعدها النظام آليا.",
        "en": "No local model is available; here are the tenders at risk established by the code.",
    },
    "rejected": {
        "fr": "La rédaction proposée n'a pas pu être vérifiée ; voici la réponse établie par le code.",
        "ar": "تعذّر التحقق من الصياغة المقترحة ؛ هذا هو الجواب الذي أعده النظام آليا.",
        "en": "The proposed wording could not be validated by the check; here is the answer established by the code.",
    },
    "data_unavailable": {
        "fr": "Les données des marchés sont indisponibles.",
        "ar": "بيانات الصفقات غير متاحة.",
        "en": "The tender data is unavailable.",
    },
    "draft_prepared": {
        "fr": "Le projet de relance est prêt, « projet à valider » : une personne doit le valider, rien n'est envoyé.",
        "ar": "تم إعداد مشروع تذكير « مشروع للمصادقة » : يجب أن يصادق عليه شخص، ولم يُرسل أي شيء.",
        "en": "The reminder draft is ready, draft to be validated: a person must validate it, nothing is sent.",
    },
}
HEADER_KEYS = ("fallback", "no_model", "rejected")


def render(output: BriefingOutput, language: str, header_key: str | None = "fallback") -> str:
    """Header (when `header_key` is not None), the summary, then one `• line` per item."""
    lang = lang_of(language)
    parts: list[str] = []
    if header_key is not None:
        parts.append(TEXTS[header_key][lang])
    parts.append(output.summary)
    parts.extend(f"• {item.line}" for item in output.items)
    return "\n".join(parts)


def output_from_facts(facts: list[Fact]) -> BriefingOutput:
    """Rebuild the output from the tool facts: the `summary` fact, then every `items.line` fact in token order.
    User facts and any other path are ignored."""
    tool_facts = [f for f in facts if f.source == "tool"]
    summary = next((f.display for f in tool_facts if f.path == "summary"), "")
    ordered = sorted((f for f in tool_facts if f.path == "items.line"), key=lambda f: int(f.token[2:-1]))
    return BriefingOutput(summary=summary, items=[BriefingLine(line=f.display) for f in ordered])
