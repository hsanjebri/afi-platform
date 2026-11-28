"""Read-only SPARQL guard: only SELECT and ASK, no federation, no dataset clause, closed bindings."""
import re
from dataclasses import dataclass
from typing import Literal

from rdflib import Literal as RdfLiteral
from rdflib import URIRef
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE, QueryRefused

MAX_QUERY_CHARS = 20_000
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_XSD_INTEGER = "http://www.w3.org/2001/XMLSchema#integer"


@dataclass(frozen=True)
class PreparedQuery:
    text: str
    form: Literal["select", "ask"]


def _walk(node: object):
    """Yield every CompValue reachable from a parse tree or algebra."""
    seen: set[int] = set()
    stack = [node]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        if isinstance(item, dict):
            seen.add(id(item))
            if isinstance(item, CompValue):
                yield item
            stack.extend(item.values())
        elif isinstance(item, (list, tuple)):
            seen.add(id(item))
            stack.extend(item)
        elif hasattr(item, "asList") and not isinstance(item, str):
            seen.add(id(item))
            stack.extend(item.asList())


def _check(text: str) -> Literal["select", "ask"]:
    if len(text) > MAX_QUERY_CHARS:
        raise QueryRefused("too_long")
    try:
        parsed = parseQuery(text)
        algebra = prepareQuery(text).algebra
    except Exception:
        raise QueryRefused("not_a_query") from None
    name = getattr(algebra, "name", None)
    if name == "SelectQuery":
        form: Literal["select", "ask"] = "select"
    elif name == "AskQuery":
        form = "ask"
    else:
        raise QueryRefused("form")
    for tree in (parsed, algebra):
        for comp in _walk(tree):
            if comp.name == "DatasetClause":
                raise QueryRefused("dataset_clause")
    for tree in (parsed, algebra):
        for comp in _walk(tree):
            if comp.name in ("ServiceGraphPattern", "Service"):
                raise QueryRefused("service")
    return form


def _render(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise QueryRefused("binding_value")
    if isinstance(value, int):
        return RdfLiteral(value, datatype=URIRef(_XSD_INTEGER)).n3()
    if value.startswith((NAMESPACE, INDIVIDUALS)):
        if re.search(r"[\s<>\"{}|\\^`]", value):
            raise QueryRefused("binding_value")
        return URIRef(value).n3()
    return RdfLiteral(value).n3()


def prepare(query: str, bindings: dict[str, str | int] | None = None) -> PreparedQuery:
    """Check the query, append bindings as a trailing VALUES clause, check the whole text again."""
    form = _check(query)
    text = query
    if bindings:
        names = list(bindings)
        for name in names:
            if not isinstance(name, str) or not _NAME.match(name):
                raise QueryRefused("binding_name")
        header = " ".join("?" + n for n in names)
        row = " ".join(_render(bindings[n]) for n in names)
        text = f"{query}\nVALUES ({header}) {{ ({row}) }}"
        form = _check(text)
    return PreparedQuery(text=text, form=form)
