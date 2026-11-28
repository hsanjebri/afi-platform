"""Legal assistant for Rassed: answers questions about AFI procurement regulations.

The assistant cites the exact article and version for every answer.  The only
write path is ``proc_legal.import_source``; this module is read-only.

Scope guard
-----------
``scope.classify`` runs on the raw question *before* any search or article
lookup.  When the result is ``"off_topic"`` the function returns immediately
with ``outcome="out_of_scope"`` and no search call is made.

Abstention
----------
When the corpus search returns no results (or raises ``SearchUnavailable``)
the reply is ``outcome="abstained"`` with an explanatory code-written text.
No model drafts a reply; every answer is cited text or a code-written message.

Language
--------
The legal corpus contains French and Arabic only (``proc_legal.contract.Language``).
Tunisian (``aeb``) questions are answered in Arabic.  English questions fall
back to French.  The ``reply_language`` returned in ``LegalReply`` reflects
the detected or requested language.
"""
from __future__ import annotations

import logging

from modules.proc_assistant import languages, scope
from modules.proc_assistant.contract import LegalCitation, LegalReply, LegalRequest
from modules.proc_legal import contract as legal

log = logging.getLogger("proc_assistant.legal")

# ---------------------------------------------------------------------------
# Code-written texts (digit-free — grounding_problems(text, []) == [])
# ---------------------------------------------------------------------------

_ABSTAINED: dict[str, str] = {
    "fr": (
        "Je n'ai pas trouvé d'article correspondant à cette question dans le corpus réglementaire disponible. "
        "Vérifiez que la question porte sur un texte importé, ou reformulez en citant le numéro d'article."
    ),
    "ar": (
        "لم أعثر على مادة مطابقة لهذا السؤال في المجموعة التنظيمية المتاحة. "
        "تأكد من أن السؤال يتعلق بنص مُدرج، أو أعد الصياغة مع ذكر رقم المادة."
    ),
}
_ABSTAINED["aeb"] = _ABSTAINED["ar"]

_UNAVAILABLE: dict[str, str] = {
    "fr": (
        "Le corpus réglementaire est momentanément indisponible. Réessayez plus tard."
    ),
    "ar": (
        "المجموعة التنظيمية غير متاحة مؤقتا. أعيدوا المحاولة لاحقا."
    ),
}
_UNAVAILABLE["aeb"] = _UNAVAILABLE["ar"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _legal_language(reply_language: str) -> legal.Language:
    """Map the assistant's reply language to a legal-corpus language code."""
    return "ar" if reply_language in ("ar", "aeb") else "fr"


def _citation(hit: legal.LegalHit) -> LegalCitation:
    return LegalCitation(
        text_id=hit.text_id,
        article=hit.article,
        version=hit.version,
        heading=hit.heading,
        excerpt=hit.excerpt,
    )


def _cited_text(hits: list[legal.LegalHit], reply_language: str) -> str:
    """Format cited articles into a code-written reply: heading then excerpt, one block per hit."""
    sep = "\n\n"
    blocks = []
    for hit in hits:
        block = f"{hit.heading}\n{hit.excerpt}" if hit.heading else hit.excerpt
        blocks.append(block)
    return sep.join(blocks)


# ---------------------------------------------------------------------------
# Public entry-point
# ---------------------------------------------------------------------------

def ask(request: LegalRequest) -> LegalReply:
    """Answer one legal question; never raises.

    Flow:
    1. ``scope.classify`` → off_topic → immediate refusal, no search.
    2. Language resolution.
    3. ``proc_legal.search`` → hits → cite verbatim.
    4. No hits → abstain.
    5. ``SearchUnavailable`` or any unexpected error → unavailable.
    """
    # 1. Pre-routing scope guard
    if scope.classify(request.question) == "off_topic":
        resolved = languages.resolve(request.question, request.language)
        text = scope.legal_refusal(resolved.reply_language)
        log.info("legal out_of_scope: pre-routing guard fired")
        return LegalReply(
            text=text,
            outcome="out_of_scope",
            language=resolved.reply_language,
            model_written=False,
        )

    # 2. Language resolution
    resolved = languages.resolve(request.question, request.language)
    reply_language = resolved.reply_language
    corpus_language = _legal_language(reply_language)

    # 3. Search the corpus (search() raises SearchUnavailable when the index is down)
    try:
        hits = legal.search(request.question, k=5, language=corpus_language)
    except legal.SearchUnavailable as exc:
        log.warning("legal search unavailable: %s", exc.error_class)
        return LegalReply(
            text=_UNAVAILABLE[reply_language],
            outcome="unavailable",
            language=reply_language,
            model_written=False,
        )
    except Exception as exc:
        log.warning("legal search failed: %s", type(exc).__name__)
        return LegalReply(
            text=_UNAVAILABLE[reply_language],
            outcome="unavailable",
            language=reply_language,
            model_written=False,
        )

    # 4. No hits → abstain
    if not hits:
        log.info("legal abstained: no hits for question")
        return LegalReply(
            text=_ABSTAINED[reply_language],
            outcome="abstained",
            language=reply_language,
            model_written=False,
        )

    # 5. Cite verbatim — no model involved
    citations = [_citation(h) for h in hits]
    text = _cited_text(hits, reply_language)
    log.info("legal cited: %d article(s)", len(citations))
    return LegalReply(
        text=text,
        outcome="cited",
        language=reply_language,
        model_written=False,
        citations=citations,
    )
