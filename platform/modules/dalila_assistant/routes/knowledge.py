"""Route `knowledge`: AFI's written texts, shown verbatim as citations.

Code-only words: the passages never reach a model. Only public passages are kept (internal and confidential
passages are dropped before anything else). An excerpt is data: it goes into its citation, never into the reply text.
"""
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict

from modules.dalila_assistant.models import MAX_EXCERPT_CHARS, Citation, RouteName
from modules.dalila_assistant.routes.base import RouteCall, RouteContext, RouteDefinition, RouteResult
from modules.dalila_conversation.contract import Lang
from modules.dalila_semantic import contract as dalila_semantic

MAX_PASSAGES = 5

INTRO: dict[Lang, str] = {
    "fr": "Voici les passages des textes de l'AFI les plus proches de votre question :",
    "ar": "إليك أقرب المقاطع من نصوص الوكالة إلى سؤالك:",
    "en": "Here are the passages from AFI's texts closest to your question:",
    "de": "Hier sind die Passagen aus den Texten der AFI, die Ihrer Frage am nächsten kommen:",
    "tr": "Sorunuza en yakın AFI metinlerinden pasajlar şunlardır:",
}
NO_WRITTEN_SOURCE: dict[Lang, str] = {
    "fr": "Aucun texte écrit de l'AFI ne répond à cette question pour l'instant.",
    "ar": "لا يوجد حاليا أي نص مكتوب من الوكالة يجيب عن هذا السؤال.",
    "en": "No written AFI text answers this question for now.",
    "de": "Derzeit beantwortet kein schriftlicher Text der AFI diese Frage.",
    "tr": "Şu an için bu soruyu yanıtlayan yazılı bir AFI metni yok.",
}
UNAVAILABLE: dict[Lang, str] = {
    "fr": "La recherche dans les textes de l'AFI est momentanément indisponible. Réessayez plus tard.",
    "ar": "البحث في نصوص الوكالة غير متاح حاليا. يرجى المحاولة لاحقا.",
    "en": "Searching AFI's texts is unavailable for the moment. Please try again later.",
    "de": "Die Suche in den Texten der AFI ist vorübergehend nicht verfügbar. Bitte versuchen Sie es später erneut.",
    "tr": "AFI metinlerinde arama şu anda kullanılamıyor. Lütfen daha sonra tekrar deneyin.",
}
NEEDS_INPUT: dict[Lang, str] = {
    "fr": "Précisez votre question sur les textes de l'AFI.",
    "ar": "يرجى توضيح سؤالك حول نصوص الوكالة.",
    "en": "Please make your question about AFI's texts more precise.",
    "de": "Bitte präzisieren Sie Ihre Frage zu den Texten der AFI.",
    "tr": "Lütfen AFI metinleriyle ilgili sorunuzu netleştirin.",
}


class PassageView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    excerpt: str


class KnowledgeOutput(BaseModel):
    """The tool's output; never given to a model (the route is code-only)."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    passages: list[PassageView]


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _citation(passage: dalila_semantic.KnowledgePassage) -> Citation:
    source = passage.citation if isinstance(passage.citation, dict) else {}
    return Citation(
        kind="source_page",
        title=passage.title or passage.source,
        url=_text(source.get("final_url")) or _text(source.get("url")),
        fetched_at=_text(source.get("fetched_at")),
        excerpt=passage.excerpt[:MAX_EXCERPT_CHARS],
        label="internal",
    )


def _answer_text(citations: list[Citation]) -> dict[Lang, str]:
    titles = "\n".join(f"- {citation.title}" for citation in citations)
    return {lang: f"{intro}\n{titles}" for lang, intro in INTRO.items()}


@dataclass(frozen=True)
class KnowledgeRoute:
    name: RouteName = "knowledge"
    description_fr: str = "Question sur les textes, guides et pages publiques de l'AFI (procédures, démarches, rôle)"
    output_model: type[BaseModel] | None = KnowledgeOutput
    opaque_fields: frozenset[str] = frozenset({"passages"})
    model_words: bool = False
    prompt_hint: dict[Lang, str] = field(default_factory=lambda: dict(INTRO))

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        try:
            result = dalila_semantic.search_knowledge(call.query, k=MAX_PASSAGES)
        except dalila_semantic.InputRefused:
            return RouteResult(outcome="needs_input", code_text=dict(NEEDS_INPUT))
        except Exception:  # any search failure: the route still answers in code
            return RouteResult(outcome="unavailable", code_text=dict(UNAVAILABLE))
        if result.status == "unavailable":
            return RouteResult(outcome="unavailable", code_text=dict(UNAVAILABLE))

        public = [passage for passage in result.passages if passage.level == "public"]
        kept: list[dalila_semantic.KnowledgePassage] = []
        seen: set[str] = set()
        for passage in public:
            if passage.document_id in seen:
                continue
            seen.add(passage.document_id)
            kept.append(passage)
        kept = kept[:MAX_PASSAGES]
        if not kept:
            return RouteResult(outcome="no_written_source", code_text=dict(NO_WRITTEN_SOURCE))

        citations = [_citation(passage) for passage in kept]
        output = KnowledgeOutput(passages=[PassageView(title=c.title, excerpt=c.excerpt) for c in citations])
        return RouteResult(output=output, outcome="code_answer", citations=citations,
                           code_text=_answer_text(citations), model_words=False)


DEFINITIONS: dict[RouteName, RouteDefinition] = {"knowledge": KnowledgeRoute()}
