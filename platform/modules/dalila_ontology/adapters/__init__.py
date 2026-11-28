"""Triple store adapters: an in-memory store (tests, local) and Fuseki."""
from typing import Protocol

from modules.dalila_ontology.contract import AskResult, SelectResult
from modules.dalila_ontology.sparql import PreparedQuery


class TripleStore(Protocol):
    def replace_graph(self, graph_iri: str, ntriples: bytes) -> None:
        """Replace the named graph with the given N-Triples, as one operation."""

    def query(self, prepared: PreparedQuery, *, max_rows: int) -> SelectResult | AskResult:
        """Run a prepared query; at most max_rows rows, `truncated` says when rows were dropped."""

    def query_internal(self, prepared: PreparedQuery, *, timeout_s: float | None = None) -> SelectResult | AskResult:
        """Internal read path (concepts paging): same timeout and size limits, no public row cap. `timeout_s` overrides the query timeout for this one call."""

    def ping(self) -> bool:
        """True when the store answers."""
