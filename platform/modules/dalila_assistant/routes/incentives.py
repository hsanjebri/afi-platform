"""Route `incentives`: what the written catalogue says about incentives and qualifications. Code-only words.

It calls `dalila_tools.check_incentives` and `qualify_project` for the zone in focus. While the catalogue holds no
written source (as today), the reply says so and states no rule, no figure and no advantage. Once the catalogue has
entries, each evaluation becomes one item written by code from its outcome and `presented_as`, and its citation
carries the entry's article, version and label. The visitor's profile is not known here: any outcome other than
`applies` is stated as not determined. The model never words a rule.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from modules.dalila_assistant.models import MAX_EXCERPT_CHARS, Citation, Focus, ItemBlock, ParagraphBlock
from modules.dalila_assistant.routes.base import RouteCall, RouteContext, RouteResult
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools import contract as tools

NO_WRITTEN_SOURCE = "no_written_source"


class IncentiveEntry(BaseModel):
    """One catalogue evaluation, as codes and the cited reference only."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    entry_id: str
    kind: Literal["incentive", "qualification"]
    outcome: Literal["applies", "does_not_apply", "undetermined"]
    presented_as: Literal["cited_rule", "to_confirm"]
    article: str | None = None
    version: str | None = None


class IncentivesOutput(BaseModel):
    """The tool's output. It is never given to a model: this route is code-only."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    zone_code: int | None = None
    entries: list[IncentiveEntry] = Field(default_factory=list)


NO_SOURCE_TEXT: dict[Lang, str] = {
    "fr": "Aucune source écrite ne permet encore d'indiquer des avantages ; un conseiller de l'AFI vous répondra.",
    "ar": "لا يوجد بعد أي مصدر مكتوب يسمح بذكر الامتيازات؛ سيجيبك مستشار من الوكالة.",
    "en": "No written source yet allows us to state any incentives; an AFI adviser will answer you.",
    "de": "Noch keine schriftliche Quelle erlaubt es, Vergünstigungen zu nennen; eine Beraterin oder ein Berater "
          "der AFI wird Ihnen antworten.",
    "tr": "Henüz hiçbir yazılı kaynak teşvikleri belirtmeye izin vermiyor; AFI'den bir danışman size yanıt verecek.",
}
UNAVAILABLE_TEXT: dict[Lang, str] = {
    "fr": "Le catalogue des avantages n'est pas disponible pour le moment. Réessayez plus tard.",
    "ar": "قائمة الامتيازات غير متاحة حاليا. حاول لاحقا.",
    "en": "The incentive catalogue is not available right now. Please try again later.",
    "de": "Der Katalog der Vergünstigungen ist derzeit nicht verfügbar. Bitte versuchen Sie es später erneut.",
    "tr": "Teşvik kataloğu şu anda kullanılamıyor. Lütfen daha sonra tekrar deneyin.",
}
INTRO: dict[Lang, str] = {
    "fr": "Voici ce que disent les textes écrits du catalogue de l'AFI :",
    "ar": "هذا ما تقوله النصوص المكتوبة في قائمة الوكالة:",
    "en": "Here is what the written texts of AFI's catalogue say:",
    "de": "Das sagen die schriftlichen Texte des AFI-Katalogs:",
    "tr": "AFI kataloğunun yazılı metinleri şunları söylüyor:",
}
OUTCOME_TEXT: dict[str, dict[Lang, str]] = {
    "cited_rule": {
        "fr": "s'applique selon le texte cité",
        "ar": "ينطبق حسب النص المذكور",
        "en": "applies according to the cited text",
        "de": "gilt laut dem zitierten Text",
        "tr": "alıntılanan metne göre uygulanır",
    },
    "to_confirm": {
        "fr": "s'appliquerait, à confirmer par l'AFI",
        "ar": "قد ينطبق، في انتظار تأكيد الوكالة",
        "en": "would apply, to be confirmed by AFI",
        "de": "würde gelten, von der AFI zu bestätigen",
        "tr": "uygulanabilir, AFI tarafından onaylanmalı",
    },
    "undetermined": {
        "fr": "non déterminé sans votre profil",
        "ar": "غير محدد دون معرفة ملفك",
        "en": "not determined without your profile",
        "de": "ohne Ihr Profil nicht bestimmt",
        "tr": "profiliniz olmadan belirlenemez",
    },
}
FOOTER: dict[Lang, str] = {
    "fr": "Ces indications ne valent pas décision ; une personne de l'AFI décide.",
    "ar": "هذه المعطيات ليست قرارا؛ يقرر شخص من الوكالة.",
    "en": "This is not a decision; a person at AFI decides.",
    "de": "Dies ist keine Entscheidung; eine Person der AFI entscheidet.",
    "tr": "Bu bir karar değildir; AFI'den bir kişi karar verir.",
}
LANGS: tuple[Lang, ...] = ("fr", "ar", "en", "de", "tr")


def _outcome_key(evaluation) -> str:
    if evaluation.outcome != "applies":
        return "undetermined"
    return evaluation.presented_as


def item_text(evaluation, lang: Lang) -> str:
    """One evaluation in one language, written by code from its outcome, `presented_as` and cited reference."""
    title = evaluation.title_ar if lang == "ar" else evaluation.title_fr
    text = f"{title} : {OUTCOME_TEXT[_outcome_key(evaluation)][lang]}"
    cite = evaluation.entry.citation
    if cite is not None:
        text += f" ({cite.article}, {cite.version})"
    return text


def _citation(evaluation) -> Citation | None:
    cite = evaluation.entry.citation
    if cite is None:
        return None
    return Citation(kind="catalogue", title=cite.text, document=cite.text_id, article=cite.article,
                    version=cite.version, excerpt=(cite.quote or "")[:MAX_EXCERPT_CHARS],
                    label=evaluation.entry.label)


def _entry(evaluation, kind) -> IncentiveEntry:
    cite = evaluation.entry.citation
    return IncentiveEntry(entry_id=evaluation.entry.entry_id, kind=kind, outcome=evaluation.outcome,
                          presented_as=evaluation.presented_as, article=cite.article if cite else None,
                          version=cite.version if cite else None)


class IncentivesRoute:
    name = "incentives"
    description_fr = ("Avantages, incitations, primes ou conditions d'éligibilité d'un projet d'investissement "
                      "selon les textes écrits.")
    output_model = IncentivesOutput
    opaque_fields: frozenset[str] = frozenset()
    model_words = False
    prompt_hint: dict[Lang, str] = {
        "fr": "Le visiteur demande quels avantages ou incitations s'appliquent à son projet.",
        "ar": "يسأل الزائر عن الامتيازات أو الحوافز التي تنطبق على مشروعه.",
        "en": "The visitor asks which incentives or advantages apply to the project.",
        "de": "Der Besucher fragt, welche Vergünstigungen für sein Projekt gelten.",
        "tr": "Ziyaretçi projesine hangi teşviklerin uygulandığını soruyor.",
    }

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        zone_code = call.zone_code if call.zone_code is not None else ctx.state.focus_zone_code
        focus = Focus(zone_code=zone_code, lot_ids=list(ctx.state.focus_lot_ids))
        try:
            results = [tools.check_incentives(zone_code=zone_code), tools.qualify_project(zone_code=zone_code)]
        except Exception:   # any tool failure: the code text says the catalogue is unavailable, nothing else
            return RouteResult(outcome="unavailable", code_text=dict(UNAVAILABLE_TEXT), focus=focus)
        pairs = [(e, r.kind) for r in results for e in r.evaluations]
        if all(r.empty_reason == NO_WRITTEN_SOURCE for r in results) or not pairs:
            return RouteResult(output=IncentivesOutput(zone_code=zone_code), outcome="no_written_source",
                               code_text=dict(NO_SOURCE_TEXT), focus=focus)
        citations = []
        for evaluation, _ in pairs:
            cite = _citation(evaluation)
            if cite is not None and cite not in citations:
                citations.append(cite)
        code_text = {
            lang: "\n".join([INTRO[lang], *(f"- {item_text(e, lang)}" for e, _ in pairs), FOOTER[lang]])
            for lang in LANGS
        }
        blocks = [ParagraphBlock(text=INTRO[ctx.language]),
                  *(ItemBlock(text=item_text(e, ctx.language)) for e, _ in pairs),
                  ParagraphBlock(text=FOOTER[ctx.language])]
        return RouteResult(
            output=IncentivesOutput(zone_code=zone_code, entries=[_entry(e, kind) for e, kind in pairs]),
            outcome="code_answer", blocks=blocks, citations=citations, code_text=code_text, focus=focus,
            model_words=False,
        )


DEFINITIONS = {"incentives": IncentivesRoute()}
