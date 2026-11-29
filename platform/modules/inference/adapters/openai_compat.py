"""Adapter for providers that speak the OpenAI-compatible HTTP shape (LunaRoute, Ollama).

STATED ASSUMPTION, to be checked by whoever holds the real key. No provider documentation or
live service was available when this was written. The adapter assumes:

* ``POST {base_url}/chat/completions`` with a JSON body ``model``, ``messages`` (``role``,
  ``content``), ``max_tokens``, ``temperature``, ``stream``; for token probabilities also
  ``logprobs: true`` and ``top_logprobs: n``; for streams ``stream_options.include_usage``.
  Reply: ``choices[0].message.content`` (text), ``usage.prompt_tokens`` and
  ``usage.completion_tokens``, ``choices[0].logprobs.content[i].top_logprobs[j]`` with
  ``token`` and ``logprob``.
* Streams are server-sent events: ``data: {json}`` lines, events separated by a blank line,
  text in ``choices[0].delta.content``, a last chunk with an empty ``choices`` and ``usage``,
  then ``data: [DONE]``.
* ``POST {base_url}/embeddings`` with ``model`` and ``input`` (a list of texts); reply
  ``data[i].index``, ``data[i].embedding``, ``usage.prompt_tokens``.
* Authentication: ``Authorization: Bearer <key>``. Priority class: ``X-AFI-Priority``
  (``live`` or ``background``), a header name that has to be confirmed.

Rules kept here: the key goes only in the Authorization header and never appears in an error,
a log record or a repr; an exception carries a kind and a status, never a body or a header
value; a malformed reply is ``invalid_response``; the model name and usage a reply claims are
not trusted (the model is the one asked for, a usage that is not a non-negative integer is a
provider failure). Nothing here decides anything.
"""
import base64
import json
import math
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
    HttpClient,
    HttpResponse,
    ImageCall,
    ImageReply,
    ProviderError,
    StreamEvent,
)
from modules.inference.adapters.http_wire import (
    MAX_BODY_BYTES,
    invalid,
    sse_data,
    status_error,
    token_count,
)

log = get_logger("inference.http")

def _usage_counts(payload: dict[str, Any]) -> tuple[int, int] | None:
    if "usage" not in payload or payload["usage"] is None:
        return None
    usage = payload["usage"]
    if not isinstance(usage, dict):
        raise invalid()
    return token_count(usage, "prompt_tokens"), token_count(usage, "completion_tokens")


_RESERVED = frozenset({"model", "messages", "max_tokens", "temperature", "logprobs", "top_logprobs",
                       "stream", "stream_options"})


def _with_options(call: ChatCall, payload: dict[str, Any]) -> dict[str, Any]:
    """The model's request options added to the body, never a reserved field (not even an absent one)."""
    extra = {k: v for k, v in call.request_options.items() if k not in _RESERVED}
    return {**payload, **extra} if extra else payload


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_logprobs(choice: dict[str, Any]) -> list[dict[str, float]] | None:
    block = choice.get("logprobs")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("content"), list):
        raise invalid()
    result: list[dict[str, float]] = []
    for token in block["content"]:
        if not isinstance(token, dict) or not isinstance(token.get("top_logprobs"), list):
            raise invalid()
        entry: dict[str, float] = {}
        for alt in token["top_logprobs"]:
            if (not isinstance(alt, dict) or not isinstance(alt.get("token"), str)
                    or not _is_number(alt.get("logprob"))):
                raise invalid()
            entry[alt["token"]] = float(alt["logprob"])
        result.append(entry)
    return result


class OpenAICompatAdapter:
    supports_abort = True  # the HTTP client watches `budget.abort` and ends the call with `preempted`

    def __init__(self, provider: str, base_url: str | None, http: HttpClient,
                 api_key: SecretStr | str | None = None, *, require_key: bool):
        self._provider = provider
        self._base_url = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
        self._http = http
        if isinstance(api_key, str):
            api_key = SecretStr(api_key)
        self._key = api_key if api_key is not None and api_key.get_secret_value().strip() else None
        self._require_key = require_key

    def __repr__(self) -> str:
        return f"OpenAICompatAdapter(provider={self._provider!r})"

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
        }
        if self._key is not None:
            secret = self._key.get_secret_value().strip()
            if "\r" in secret or "\n" in secret:
                raise ProviderError("not_configured")
            headers["Authorization"] = f"Bearer {secret}"
        return headers

    def _log(self, model_name: str, status: int | None, kind: str, started: float) -> None:
        if log.isEnabledFor(10):
            log.debug("provider=%s model=%s status=%s kind=%s latency_ms=%d", self._provider,
                      model_name, status, kind, int((time.monotonic() - started) * 1000))

    def _post(self, path: str, payload: dict[str, Any], priority: str, budget: Budget, *,
              require_local: bool, stream: bool, model_name: str, started: float) -> HttpResponse:
        base = self._check_configured()
        headers = self._headers(priority, stream=stream)
        body = json.dumps(payload).encode()
        try:
            response = self._http.post(base + path, headers, body, budget, require_local=require_local)
        except ProviderError as exc:
            self._log(model_name, exc.status, exc.kind, started)
            raise
        except Exception:
            self._log(model_name, None, "unexpected", started)
            raise ProviderError("unexpected") from None
        status = response.status
        if not 200 <= status <= 299:
            response.close()
            error = status_error(status)
            self._log(model_name, status, error.kind, started)
            raise error
        return response

    def _read_json(self, response: HttpResponse, model_name: str, started: float) -> dict[str, Any]:
        status = response.status
        try:
            with response:
                raw = response.read(MAX_BODY_BYTES)
            payload = json.loads(raw)
        except ProviderError as exc:
            self._log(model_name, status, exc.kind, started)
            raise
        except Exception:  # not JSON, not UTF-8, too deep: the reply is never echoed
            self._log(model_name, status, "invalid_response", started)
            raise invalid(status) from None
        if not isinstance(payload, dict):
            self._log(model_name, status, "invalid_response", started)
            raise invalid(status)
        return payload

    # -- operations ------------------------------------------------------------------------

    def chat(self, call: ChatCall, budget: Budget) -> ChatReply:
        started = time.monotonic()
        self._check_configured()
        payload: dict[str, Any] = {
            "model": call.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in call.messages],
            "max_tokens": call.max_tokens,
            "temperature": call.temperature,
            "stream": False,
        }
        if call.top_logprobs:
            payload["logprobs"] = True
            payload["top_logprobs"] = call.top_logprobs
        response = self._post("/chat/completions", _with_options(call, payload), call.priority, budget,
                              require_local=call.require_local, stream=False,
                              model_name=call.model_name, started=started)
        status = response.status
        data = self._read_json(response, call.model_name, started)
        try:
            choices = data["choices"]
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise invalid(status)
            choice = choices[0]
            message = choice["message"]
            text = message["content"]
            if not isinstance(text, str) or text == "":
                raise invalid(status)
            counts = _usage_counts(data)
            top = _parse_logprobs(choice) if call.top_logprobs else None
        except ProviderError as exc:
            self._log(call.model_name, status, exc.kind, started)
            raise
        except (KeyError, TypeError):
            self._log(call.model_name, status, "invalid_response", started)
            raise invalid(status) from None
        self._log(call.model_name, status, "ok", started)
        in_tokens, out_tokens = counts or (0, 0)
        return ChatReply(text=text, input_tokens=in_tokens, output_tokens=out_tokens, top_logprobs=top)

    def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]:
        started = time.monotonic()
        self._check_configured()
        payload: dict[str, Any] = {
            "model": call.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in call.messages],
            "max_tokens": call.max_tokens,
            "temperature": call.temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        response = self._post("/chat/completions", _with_options(call, payload), call.priority, budget,
                              require_local=call.require_local, stream=True,
                              model_name=call.model_name, started=started)
        status = response.status
        kind = "ok"
        try:
            extended = False
            counts: tuple[int, int] | None = None
            done = False
            has_text = False
            for data in sse_data(response, status):
                if data == "[DONE]":
                    done = True
                    break
                text, usage = self._parse_stream_event(data, status)
                if usage is not None:
                    counts = usage
                if text:
                    has_text = True
                    if not extended:
                        # the per-attempt bound held until here: only now can the stream no
                        # longer fall back, so it may run to the whole-call deadline
                        response.extend_deadline(stream_deadline)
                        extended = True
                    yield StreamEvent(text=text)
            if not done or not has_text:
                raise invalid(status)
            if not extended:
                response.extend_deadline(stream_deadline)
            in_tokens, out_tokens = counts if counts is not None else (None, None)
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
    def _parse_stream_event(data: str, status: int) -> tuple[str, tuple[int, int] | None]:
        try:
            event = json.loads(data)
        except ValueError:
            raise invalid(status) from None
        if not isinstance(event, dict):
            raise invalid(status)
        text = ""
        choices = event.get("choices")
        if choices is not None:
            if not isinstance(choices, list):
                raise invalid(status)
            if choices:
                choice = choices[0]
                delta = choice.get("delta") if isinstance(choice, dict) else None
                if not isinstance(delta, dict):
                    raise invalid(status)
                content = delta.get("content")
                if content is not None:
                    if not isinstance(content, str):
                        raise invalid(status)
                    text = content
        return text, _usage_counts(event)

    def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply:
        started = time.monotonic()
        self._check_configured()
        payload = {"model": call.model_name, "input": call.texts}
        response = self._post("/embeddings", payload, call.priority, budget,
                              require_local=call.require_local, stream=False,
                              model_name=call.model_name, started=started)
        status = response.status
        data = self._read_json(response, call.model_name, started)
        try:
            items = data["data"]
            if not isinstance(items, list) or len(items) != len(call.texts):
                raise invalid(status)
            by_index: dict[int, list[float]] = {}
            for item in items:
                index = item["index"]
                vector = item["embedding"]
                if (isinstance(index, bool) or not isinstance(index, int) or index in by_index
                        or not 0 <= index < len(call.texts)):
                    raise invalid(status)
                if (not isinstance(vector, list) or len(vector) != call.dimensions
                        or not all(_is_number(v) for v in vector)):
                    raise invalid(status)
                by_index[index] = [float(v) for v in vector]
            counts = _usage_counts(data)
        except ProviderError as exc:
            self._log(call.model_name, status, exc.kind, started)
            raise
        except (KeyError, TypeError):
            self._log(call.model_name, status, "invalid_response", started)
            raise invalid(status) from None
        self._log(call.model_name, status, "ok", started)
        vectors = [by_index[i] for i in range(len(call.texts))]
        return EmbedReply(vectors=vectors, input_tokens=counts[0] if counts else 0)

    def read_image(self, call: ImageCall, budget: Budget) -> ImageReply:
        started = time.monotonic()
        self._check_configured()
        data_url = f"data:{call.mime_type};base64,{base64.b64encode(call.image).decode('ascii')}"
        payload: dict[str, Any] = {
            "model": call.model_name,
            "messages": [
                {"role": "system", "content": call.instruction},
                {"role": "user", "content": [
                    {"type": "text", "text": "Transcribe this page."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
            "max_tokens": call.max_tokens,
            "temperature": 0,
            "stream": False,
        }
        response = self._post("/chat/completions", _with_options(call, payload), call.priority, budget,
                              require_local=call.require_local, stream=False,
                              model_name=call.model_name, started=started)
        status = response.status
        data = self._read_json(response, call.model_name, started)
        text, counts = self._parse_image_reply(data, status, call.model_name, started)
        self._log(call.model_name, status, "ok", started)
        return ImageReply(text=text, input_tokens=counts[0], output_tokens=counts[1])

    def _parse_image_reply(self, data: dict[str, Any], status: int, model_name: str,
                           started: float) -> tuple[str, tuple[int, int]]:
        try:
            choices = data["choices"]
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise invalid(status)
            text = choices[0]["message"]["content"]
            if not isinstance(text, str):
                raise invalid(status)
            counts = _usage_counts(data)
        except ProviderError as exc:
            self._log(model_name, status, exc.kind, started)
            raise
        except (KeyError, TypeError):
            self._log(model_name, status, "invalid_response", started)
            raise invalid(status) from None
        return text, counts or (0, 0)

    def close(self) -> None:
        """Nothing to release: the client keeps no connection between calls."""
