"""Adapter for Anthropic's native Messages API (chat and streaming only), switched off in the registry.

STATED ASSUMPTION, to be checked by whoever holds the real key. No provider documentation or live
service was available when this was written. The adapter assumes:

* ``POST {base_url}/v1/messages``; ``base_url`` is the origin only (no ``/v1``).
* Headers: ``x-api-key: <key>`` and ``anthropic-version: 2023-06-01``. Never ``Authorization``.
  Priority class: ``X-AFI-Priority`` (a header name that has to be confirmed).
* Body: ``model``, ``max_tokens`` (always sent, the API requires it), ``stream``, ``messages``
  without any ``system`` message, and ``system`` as a list of text blocks, one per system message.
  No sampling field (``temperature``, ``top_p``, ``top_k``) is ever sent: current models refuse
  them, and request options cannot add them.
* The payload carries exactly the strings the guards scanned, in their order, unmodified: system
  messages are never joined (joining could rebuild a value the scan saw only in pieces), and they
  are accepted only before the first user or assistant message; a system message after one is
  refused (``client``) before any request.
* Reply: ``content`` is a list of blocks; the ``text`` blocks are concatenated, ``thinking`` and
  ``redacted_thinking`` blocks (current models always think) are skipped, any other block type or
  a text block without a text string is ``invalid_response``. A reply with no text at all is
  ``invalid_response`` too, so the next model of the chain serves the call.
  ``usage.input_tokens`` and ``usage.output_tokens``.
* Streams are server-sent events with a JSON ``data`` that carries a ``type``: ``message_start``
  (input tokens), ``content_block_delta`` with ``delta.type == "text_delta"`` and ``delta.text``,
  ``message_delta`` (output tokens), ``message_stop`` (end), ``ping`` (ignored), ``error`` with
  ``error.type``; thinking blocks and their deltas are ignored. A stream that ends without
  ``message_stop``, or without any non-empty text, is ``invalid_response`` raised before anything
  is yielded, so the chain can still fall back.
* Anthropic has no embeddings, no audio and no log probabilities: ``embed`` and a call that asks
  for ``top_logprobs`` are refused as ``unsupported`` before any request, never answered with an
  invented value.

Rules kept here: the key goes only in ``x-api-key`` and never appears in an error, a log record or
a repr; an exception carries a kind and a status, never a body or a header value; the model name
and the usage a reply claims are not trusted (the model is the one asked for, a usage that is not a
non-negative integer is a provider failure). Nothing here decides anything.
"""
import json
import time
from collections.abc import Iterator
from typing import Any

from pydantic import SecretStr

from kernel.telemetry import get_logger
from modules.inference.adapters.base import (
    Budget,
    ChatCall,
    ChatReply,
    EmbedCall,
    EmbedReply,
    ErrorKind,
    HttpClient,
    HttpResponse,
    ProviderError,
    StreamEvent,
)
from modules.inference.adapters.http_wire import (
    MAX_BODY_BYTES,
    invalid,
    sse_events,
    status_error,
    token_count,
)

log = get_logger("inference.http")

ANTHROPIC_VERSION = "2023-06-01"
_RESERVED = frozenset({"model", "messages", "system", "max_tokens", "temperature", "top_p", "top_k", "stream"})
# blocks a current model adds around its answer; they carry no answer text and are skipped
_THINKING_BLOCKS = frozenset({"thinking", "redacted_thinking"})
_THINKING_DELTAS = frozenset({"thinking_delta", "signature_delta"})
# the error.type of a stream `error` event -> the kind it is reported as
_STREAM_ERRORS: dict[str, ErrorKind] = {
    "overloaded_error": "server",
    "api_error": "server",
    "rate_limit_error": "rate_limited",
    "authentication_error": "auth",
    "permission_error": "auth",
    "invalid_request_error": "client",
    "not_found_error": "client",
    "request_too_large": "client",
}


def _body(call: ChatCall, *, stream: bool) -> dict[str, Any]:
    """The request body: the scanned strings, in order, unmodified; request options never override a
    reserved field and never add a sampling field."""
    if call.top_logprobs:
        raise ProviderError("unsupported")  # Anthropic has no log probabilities
    system: list[dict[str, str]] = []
    messages: list[dict[str, str]] = []
    for m in call.messages:
        if m.role == "system":
            if messages:  # after a user or assistant message: refused, never moved or joined
                raise ProviderError("client")
            system.append({"type": "text", "text": m.content})
        else:
            messages.append({"role": m.role, "content": m.content})
    if not messages:
        raise ProviderError("client")  # the API needs at least one non-system message
    payload: dict[str, Any] = {
        "model": call.model_name,
        "messages": messages,
        "max_tokens": call.max_tokens,
        "stream": stream,
    }
    if system:
        payload["system"] = system
    extra = {k: v for k, v in call.request_options.items() if k not in _RESERVED}
    return {**payload, **extra} if extra else payload


def _usage_counts(usage: Any) -> tuple[int, int] | None:
    if usage is None:
        return None
    if not isinstance(usage, dict):
        raise invalid()
    return token_count(usage, "input_tokens"), token_count(usage, "output_tokens")


class AnthropicAdapter:
    def __init__(self, provider: str, base_url: str | None, http: HttpClient,
                 api_key: SecretStr | str | None, *, require_key: bool):
        self._provider = provider
        self._base_url = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
        self._http = http
        if isinstance(api_key, str):
            api_key = SecretStr(api_key)
        self._key = api_key if api_key is not None and api_key.get_secret_value().strip() else None
        self._require_key = require_key

    def __repr__(self) -> str:
        return f"AnthropicAdapter(provider={self._provider!r})"

    # -- helpers ---------------------------------------------------------------------------

    def _check_configured(self) -> str:
        if self._base_url is None or (self._require_key and self._key is None):
            raise ProviderError("not_configured")
        return self._base_url

    def _headers(self, priority: str, *, stream: bool) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
            "X-AFI-Priority": priority,
            "anthropic-version": ANTHROPIC_VERSION,
        }
        if self._key is not None:
            secret = self._key.get_secret_value().strip()
            if "\r" in secret or "\n" in secret:
                raise ProviderError("not_configured")
            headers["x-api-key"] = secret
        return headers

    def _log(self, model_name: str, status: int | None, kind: str, started: float) -> None:
        if log.isEnabledFor(10):
            log.debug("provider=%s model=%s status=%s kind=%s latency_ms=%d", self._provider,
                      model_name, status, kind, int((time.monotonic() - started) * 1000))

    def _post(self, payload: dict[str, Any], call: ChatCall, budget: Budget, *, stream: bool,
              started: float) -> HttpResponse:
        base = self._check_configured()
        headers = self._headers(call.priority, stream=stream)
        body = json.dumps(payload).encode()
        try:
            response = self._http.post(base + "/v1/messages", headers, body, budget,
                                       require_local=call.require_local)
        except ProviderError as exc:
            self._log(call.model_name, exc.status, exc.kind, started)
            raise
        except Exception:
            self._log(call.model_name, None, "unexpected", started)
            raise ProviderError("unexpected") from None
        status = response.status
        if not 200 <= status <= 299:
            response.close()
            error = status_error(status)
            self._log(call.model_name, status, error.kind, started)
            raise error
        return response

    # -- operations ------------------------------------------------------------------------

    def chat(self, call: ChatCall, budget: Budget) -> ChatReply:
        started = time.monotonic()
        self._check_configured()
        payload = _body(call, stream=False)
        response = self._post(payload, call, budget, stream=False, started=started)
        status = response.status
        try:
            with response:
                raw = response.read(MAX_BODY_BYTES)
            data = json.loads(raw)
        except ProviderError as exc:
            self._log(call.model_name, status, exc.kind, started)
            raise
        except Exception:  # not JSON, not UTF-8, too deep: the reply is never echoed
            self._log(call.model_name, status, "invalid_response", started)
            raise invalid(status) from None
        try:
            if not isinstance(data, dict):
                raise invalid(status)
            blocks = data["content"]
            if not isinstance(blocks, list) or not blocks:
                raise invalid(status)
            parts: list[str] = []
            for block in blocks:
                if not isinstance(block, dict):
                    raise invalid(status)
                if block.get("type") in _THINKING_BLOCKS:
                    continue
                if block.get("type") != "text" or not isinstance(block.get("text"), str):
                    raise invalid(status)
                parts.append(block["text"])
            if not "".join(parts):  # no answer text: the next model serves the call
                raise invalid(status)
            counts = _usage_counts(data.get("usage"))
        except ProviderError as exc:
            self._log(call.model_name, status, exc.kind, started)
            raise
        except (KeyError, TypeError):
            self._log(call.model_name, status, "invalid_response", started)
            raise invalid(status) from None
        self._log(call.model_name, status, "ok", started)
        in_tokens, out_tokens = counts or (0, 0)
        return ChatReply(text="".join(parts), input_tokens=in_tokens, output_tokens=out_tokens)

    def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]:
        started = time.monotonic()
        self._check_configured()
        payload = _body(call, stream=True)
        response = self._post(payload, call, budget, stream=True, started=started)
        status = response.status
        kind = "ok"
        try:
            extended = False
            in_tokens: int | None = None
            out_tokens: int | None = None
            done = False
            for name, data in sse_events(response, status):
                event = self._parse(data, status)
                etype = event.get("type", name)
                if etype == "message_stop":
                    done = True
                    break
                if etype == "error" or name == "error":
                    raise self._stream_error(event)
                if etype == "message_start":
                    message = event.get("message")
                    usage = message.get("usage") if isinstance(message, dict) else None
                    counts = _usage_counts(usage)
                    if counts is not None:
                        in_tokens, out_tokens = counts
                elif etype == "message_delta":
                    usage = event.get("usage")
                    if usage is not None:
                        if not isinstance(usage, dict):
                            raise invalid(status)
                        if "input_tokens" in usage:
                            in_tokens = token_count(usage, "input_tokens")
                        if "output_tokens" in usage:
                            out_tokens = token_count(usage, "output_tokens")
                elif etype == "content_block_start":
                    block = event.get("content_block")
                    if not isinstance(block, dict) or block.get("type") not in ({"text"} | _THINKING_BLOCKS):
                        raise invalid(status)
                elif etype == "content_block_delta":
                    delta = event.get("delta")
                    if isinstance(delta, dict) and delta.get("type") in _THINKING_DELTAS:
                        continue
                    if (not isinstance(delta, dict) or delta.get("type") != "text_delta"
                            or not isinstance(delta.get("text"), str)):
                        raise invalid(status)
                    text = delta["text"]
                    if text:
                        if not extended:
                            # the per-attempt bound held until here: only now can the stream no
                            # longer fall back, so it may run to the whole-call deadline
                            response.extend_deadline(stream_deadline)
                            extended = True
                        yield StreamEvent(text=text)
                # ping, content_block_stop and event types this adapter does not know are ignored
            if not done or not extended:  # no end, or no answer text: nothing was yielded, so it falls back
                raise invalid(status)
            yield StreamEvent(done=True, input_tokens=in_tokens, output_tokens=out_tokens)
        except ProviderError as exc:
            kind = exc.kind
            raise
        except GeneratorExit:
            kind = "abandoned"
            raise
        except Exception:
            kind = "invalid_response"
            raise invalid(status) from None
        finally:
            response.close()
            self._log(call.model_name, status, kind, started)

    @staticmethod
    def _parse(data: str, status: int) -> dict[str, Any]:
        try:
            event = json.loads(data)
        except ValueError:
            raise invalid(status) from None
        if not isinstance(event, dict):
            raise invalid(status)
        return event

    @staticmethod
    def _stream_error(event: dict[str, Any]) -> ProviderError:
        """An `error` event, by its error.type only; the message text is never read."""
        error = event.get("error")
        etype = error.get("type") if isinstance(error, dict) else None
        return ProviderError(_STREAM_ERRORS.get(etype, "invalid_response") if isinstance(etype, str)
                             else "invalid_response")

    def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply:
        """Anthropic has no embeddings: refused, no request, never a made-up vector."""
        raise ProviderError("unsupported")

    def close(self) -> None:
        """Nothing to release: the client keeps no connection between calls."""
