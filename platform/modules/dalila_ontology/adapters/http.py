"""dalila_ontology HTTP adapter: a read-only summary for the Dalila admin console. Nothing here edits the graph.

Roles are enforced by the API's permission table (app.access). The summary carries the version and counts only: no
label text, no query. An unreachable store answers 503 with a fixed code.
"""
from collections import Counter

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from modules.dalila_ontology import contract
from modules.dalila_ontology.contract import OntologyError

router = APIRouter(tags=["dalila_ontology"])


class OntologySummary(BaseModel):
    loaded: bool
    sha256: str | None = None
    source_import_run: str | None = None
    classes: int = 0
    individuals: int = 0
    individuals_by_class: dict[str, int] = {}
    read_only: bool = True  # editing the ontology is a separate decision (issue 39, out of scope)


@router.get("/dalila/ontology", response_model=OntologySummary)
def get_ontology() -> OntologySummary:
    try:
        version = contract.version()
        if version is None:
            return OntologySummary(loaded=False)
        concepts = contract.concepts()
    except OntologyError:
        raise HTTPException(503, {"reason": "ontology_unavailable"}) from None
    by_class = Counter(c.class_iri.rsplit("#", 1)[-1] for c in concepts if c.kind == "individual" and c.class_iri)
    return OntologySummary(
        loaded=True, sha256=version.sha256, source_import_run=version.source_import_run,
        classes=sum(1 for c in concepts if c.kind == "class"),
        individuals=sum(1 for c in concepts if c.kind == "individual"),
        individuals_by_class=dict(sorted(by_class.items())),
    )
