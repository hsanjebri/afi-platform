"""Knowledge search: the question is prepared as the last step, then searched by meaning in each collection."""
import logging
from itertools import zip_longest

from pydantic import ValidationError

from modules.dalila_semantic import contract
from modules.dalila_semantic.contract import (
    MAX_KNOWLEDGE_K, MAX_TEXT_CHARS, InputRefused, KnowledgePassage, KnowledgeResult, Reason,
)
from modules.dalila_semantic.ports import Ports
from modules.dalila_semantic.textprep import PrepFailed, for_model
from modules.inference.contract import InferenceError
from modules.retrieval.contract import RetrievalError

logger = logging.getLogger("modules.dalila_semantic")


def _unavailable(reasons: list[Reason]) -> KnowledgeResult:
    return KnowledgeResult(status="unavailable", passages=[], reasons=reasons)


def search_knowledge(question: str, *, k: int = 5, ports: Ports) -> KnowledgeResult:
    if not question.strip():
        raise InputRefused("blank")
    if len(question) > MAX_TEXT_CHARS:
        raise InputRefused("too_long")
    if not 1 <= k <= MAX_KNOWLEDGE_K:
        raise InputRefused("k")
    try:
        prepared, was_cut = for_model(question, ports.redact)
    except PrepFailed as exc:
        if exc.reason == "blank":
            raise InputRefused("blank") from exc
        logger.warning("knowledge search skipped: reason=%s", exc.reason)
        return _unavailable(["redaction_failed"])
    reasons: list[Reason] = ["text_truncated"] if was_cut else []

    per_collection: list[list[KnowledgePassage]] = []
    for collection in contract.KNOWLEDGE_COLLECTIONS:
        try:
            hits = ports.search(prepared, collection, k=k, level="confidential")
        except InferenceError:
            return _failed(reasons, "embedding_unavailable")
        except RetrievalError:
            return _failed(reasons, "index_unavailable")
        except ValidationError:
            return _failed(reasons, "query_refused")
        per_collection.append([
            KnowledgePassage(collection=hit.collection, document_id=hit.document_id, source=hit.source,
                             title=hit.title, excerpt=hit.excerpt, citation=dict(hit.citation),
                             level=hit.level)
            for hit in hits
        ])

    merged = [item for rank in zip_longest(*per_collection) for item in rank if item is not None][:k]
    logger.info("knowledge search: collections=%d passages=%d", len(per_collection), len(merged))
    return KnowledgeResult(status="ok" if merged else "empty", passages=merged, reasons=reasons)


def _failed(reasons: list[Reason], reason: Reason) -> KnowledgeResult:
    logger.warning("knowledge search unavailable: reason=%s", reason)
    return _unavailable([*reasons, reason])
