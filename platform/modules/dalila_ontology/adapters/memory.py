"""In-memory triple store on rdflib, for tests and local runs."""
import threading

import rdflib.plugins.sparql
from rdflib import BNode, Dataset, Graph, URIRef
from rdflib import Literal as RdfLiteral

from modules.dalila_ontology.contract import AskResult, SelectResult, Term
from modules.dalila_ontology.sparql import PreparedQuery

rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS = False  # never fetch a graph named in a query


def _term(value: object) -> Term:
    if isinstance(value, URIRef):
        return Term(kind="iri", value=str(value), lang=None, datatype=None)
    if isinstance(value, BNode):
        return Term(kind="bnode", value=str(value), lang=None, datatype=None)
    if isinstance(value, RdfLiteral):
        return Term(
            kind="literal", value=str(value), lang=value.language,
            datatype=str(value.datatype) if value.datatype else None,
        )
    return Term(kind="literal", value=str(value), lang=None, datatype=None)


class MemoryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._dataset = Dataset(default_union=True)

    def replace_graph(self, graph_iri: str, ntriples: bytes) -> None:
        fresh = Graph(identifier=URIRef(graph_iri))
        fresh.parse(data=ntriples, format="nt")
        with self._lock:
            old = self._dataset
            new = Dataset(default_union=True)
            for name in old.graphs():
                if str(name.identifier) != graph_iri and len(name):
                    target = new.graph(name.identifier)
                    for triple in name:
                        target.add(triple)
            target = new.graph(URIRef(graph_iri))
            for triple in fresh:
                target.add(triple)
            self._dataset = new

    def _run(self, prepared: PreparedQuery, max_rows: int | None) -> SelectResult | AskResult:
        with self._lock:
            dataset = self._dataset
        result = dataset.query(prepared.text)
        if prepared.form == "ask":
            return AskResult(value=bool(result.askAnswer))
        variables = [str(v) for v in result.vars]
        rows: list[dict[str, Term]] = []
        truncated = False
        for row in result:
            if max_rows is not None and len(rows) >= max_rows:
                truncated = True
                break
            rows.append({v: _term(row[v]) for v in variables if row[v] is not None})
        return SelectResult(variables=variables, rows=rows, truncated=truncated)

    def query(self, prepared: PreparedQuery, *, max_rows: int) -> SelectResult | AskResult:
        return self._run(prepared, max_rows)

    def query_internal(self, prepared: PreparedQuery, *, timeout_s: float | None = None) -> SelectResult | AskResult:
        return self._run(prepared, None)

    def ping(self) -> bool:
        return True
