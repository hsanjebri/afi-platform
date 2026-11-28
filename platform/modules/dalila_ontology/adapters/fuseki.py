"""Fuseki triple store over HTTP (urllib): bounded in time and size, never follows a redirect."""
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from modules.dalila_ontology.contract import AskResult, SelectResult, StoreUnavailable, Term
from modules.dalila_ontology.sparql import PreparedQuery

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_CHUNK = 64 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _term(cell: dict) -> Term:
    kind = cell.get("type")
    if kind == "uri":
        return Term(kind="iri", value=str(cell["value"]), lang=None, datatype=None)
    if kind == "bnode":
        return Term(kind="bnode", value=str(cell["value"]), lang=None, datatype=None)
    return Term(
        kind="literal", value=str(cell["value"]), lang=cell.get("xml:lang"), datatype=cell.get("datatype"),
    )


class FusekiStore:
    def __init__(self, base_url: str, query_timeout_s: float, load_timeout_s: float, health_timeout_s: float) -> None:
        self._base = base_url.rstrip("/")
        self._query_timeout_s = query_timeout_s
        self._load_timeout_s = load_timeout_s
        self._health_timeout_s = health_timeout_s

    def _call(self, request: urllib.request.Request, timeout_s: float) -> bytes:
        """One bounded round trip: total deadline, 8 MiB cap, any failure is a StoreUnavailable reason."""
        deadline = time.monotonic() + timeout_s
        try:
            with _OPENER.open(request, timeout=timeout_s) as response:
                if response.status not in (200, 201, 204):
                    raise StoreUnavailable("bad_status")
                chunks: list[bytes] = []
                size = 0
                while True:
                    if time.monotonic() > deadline:
                        raise StoreUnavailable("timeout")
                    chunk = response.read(_CHUNK)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise StoreUnavailable("response_too_large")
                    chunks.append(chunk)
                return b"".join(chunks)
        except StoreUnavailable:
            raise
        except urllib.error.HTTPError:
            raise StoreUnavailable("bad_status") from None
        except (TimeoutError, socket.timeout):
            raise StoreUnavailable("timeout") from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, (TimeoutError, socket.timeout)):
                raise StoreUnavailable("timeout") from None
            raise StoreUnavailable("unreachable") from None
        except OSError:
            raise StoreUnavailable("unreachable") from None
        except Exception:
            raise StoreUnavailable("store_error") from None

    def _sparql(self, text: str, timeout_s: float, max_rows: int | None) -> SelectResult | AskResult:
        request = urllib.request.Request(
            f"{self._base}/sparql",
            data=urllib.parse.urlencode({"query": text}).encode("utf-8"),
            method="POST",
            headers={
                "Accept": "application/sparql-results+json",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        body = self._call(request, timeout_s)
        try:
            payload = json.loads(body.decode("utf-8"))
            if "boolean" in payload:
                return AskResult(value=bool(payload["boolean"]))
            variables = [str(v) for v in payload["head"]["vars"]]
            rows: list[dict[str, Term]] = []
            truncated = False
            for binding in payload["results"]["bindings"]:
                if max_rows is not None and len(rows) >= max_rows:
                    truncated = True
                    break
                rows.append({name: _term(cell) for name, cell in binding.items()})
            return SelectResult(variables=variables, rows=rows, truncated=truncated)
        except Exception:
            raise StoreUnavailable("bad_response") from None

    def replace_graph(self, graph_iri: str, ntriples: bytes) -> None:
        request = urllib.request.Request(
            f"{self._base}/data?{urllib.parse.urlencode({'graph': graph_iri})}",
            data=ntriples,
            method="PUT",
            headers={"Content-Type": "application/n-triples; charset=utf-8"},
        )
        self._call(request, self._load_timeout_s)

    def query(self, prepared: PreparedQuery, *, max_rows: int) -> SelectResult | AskResult:
        return self._sparql(prepared.text, self._query_timeout_s, max_rows)

    def query_internal(self, prepared: PreparedQuery, *, timeout_s: float | None = None) -> SelectResult | AskResult:
        return self._sparql(prepared.text, self._query_timeout_s if timeout_s is None else timeout_s, None)

    def ping(self) -> bool:
        """True when the store answers an ASK within the health timeout; one round trip."""
        result = self._sparql("ASK {}", self._health_timeout_s, None)
        return isinstance(result, AskResult)
