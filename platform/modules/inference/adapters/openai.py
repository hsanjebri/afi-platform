"""Adapter for OpenAI's own API: the five provider calls, switched off in the registry.

STATED ASSUMPTION, to be checked by whoever holds the real key. No provider documentation or live
service was available when this was written. The adapter assumes:

* ``chat``, ``chat_stream`` and ``embed`` are the OpenAI shape described in ``openai_compat.py``
  (``POST {base_url}/chat/completions`` and ``/embeddings``); they are delegated to
  ``OpenAICompatAdapter``, there is no second protocol. ``base_url`` ends with ``/v1``, like LunaRoute's.
* ``transcribe``: ``POST {base_url}/audio/transcriptions``, ``multipart/form-data`` with a ``file``
  part (a file name from the mime type) and a ``model`` field, plus ``language`` (ISO 639-1) only when
  the call carries a two-letter one; reply JSON ``{"text": "...", "language"?: "..."}``.
* ``speak``: ``POST {base_url}/audio/speech`` with JSON ``model``, ``input`` (1 to 4096 characters),
  ``voice`` (one of ``OPENAI_VOICES``) and ``response_format: "wav"``; the reply body is the audio.
* Authentication: ``Authorization: Bearer <key>``. Priority class: ``X-AFI-Priority``.

Rules kept here: the key goes only in the Authorization header and never appears in an error, a log
record or a repr; an exception carries a kind and a status, never a body or a header value; a
malformed reply is ``invalid_response``; a value that could break a multipart header (a line break)
is refused before any byte is sent. Nothing here decides anything.
"""
import json
import re
from collections.abc import Iterator
from typing import Any

from pydantic import SecretStr

from modules.inference.adapters.base import (
    Budget,
    ChatCall,
    ChatReply,
    EmbedCall,
    EmbedReply,
    HttpClient,
    HttpResponse,
    ProviderError,
    SpeakCall,
    SpeakReply,
    StreamEvent,
    TranscribeCall,
    TranscribeReply,
)
from modules.inference.adapters.http_wire import invalid, multipart, status_error
from modules.inference.adapters.openai_compat import OpenAICompatAdapter

MAX_SPEAK_CHARS = 4096
MAX_JSON_BYTES = 1_048_576
MAX_AUDIO_BYTES = 16_777_216
# the voices the speech endpoint is documented to take; an unknown one is refused before any I/O (to_confirm)
OPENAI_VOICES: frozenset[str] = frozenset(
    {"alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"})
_FILE_NAMES = {"audio/wav": "audio.wav", "audio/x-wav": "audio.wav", "audio/mpeg": "audio.mp3",
               "audio/webm": "audio.webm", "audio/ogg": "audio.ogg", "audio/mp4": "audio.m4a"}
_LANGUAGE = re.compile(r"^[a-z]{2}$")


def _client() -> ProviderError:
    return ProviderError("client")


def _no_line_break(*values: str) -> None:
    if any("\r" in v or "\n" in v for v in values):
        raise _client()


class OpenAIAdapter:
    def __init__(self, base_url: str | None, http: HttpClient, api_key: SecretStr | str | None = None, *,
                 require_key: bool = True):
        self._base_url = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
        self._http = http
        if isinstance(api_key, str):
            api_key = SecretStr(api_key)
        self._key = api_key if api_key is not None and api_key.get_secret_value().strip() else None
        self._require_key = require_key
        self._chat = OpenAICompatAdapter("openai", base_url, http, api_key, require_key=require_key)

    def __repr__(self) -> str:
        return "OpenAIAdapter()"

    # -- chat, stream and embed: the OpenAI shape, delegated --------------------------------

    def chat(self, call: ChatCall, budget: Budget) -> ChatReply:
        return self._chat.chat(call, budget)

    def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]:
        return self._chat.chat_stream(call, budget, stream_deadline=stream_deadline)

    def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply:
        return self._chat.embed(call, budget)

    # -- speech ----------------------------------------------------------------------------

    def _configured(self) -> tuple[str, str | None]:  # base URL, key
        if self._base_url is None or (self._require_key and self._key is None):
            raise ProviderError("not_configured")
        secret = None
        if self._key is not None:
            secret = self._key.get_secret_value().strip()
            if "\r" in secret or "\n" in secret:
                raise ProviderError("not_configured")
        return self._base_url, secret

    def _send(self, base: str, path: str, secret: str | None, content_type: str, body: bytes, priority: str,
              budget: Budget, *, require_local: bool, accept: str) -> HttpResponse:
        headers = {"Content-Type": content_type, "Accept": accept, "X-AFI-Priority": priority}
        if secret is not None:
            headers["Authorization"] = f"Bearer {secret}"
        try:
            response = self._http.post(base + path, headers, body, budget, require_local=require_local)
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("unexpected") from None
        if not 200 <= response.status <= 299:
            response.close()
            raise status_error(response.status)
        return response

    @staticmethod
    def _read(response: HttpResponse, max_bytes: int) -> bytes:
        status = response.status
        try:
            with response:
                return response.read(max_bytes)
        except ProviderError:
            raise
        except Exception:
            raise invalid(status) from None

    def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply:
        base, secret = self._configured()
        if not call.audio or not call.mime_type or not call.model_name:
            raise _client()
        language = call.language if call.language is not None and _LANGUAGE.match(call.language) else None
        _no_line_break(call.mime_type, call.model_name)
        filename = _FILE_NAMES.get(call.mime_type.split(";", 1)[0].strip().lower(), "audio.bin")
        fields = {"model": call.model_name}
        if language is not None:
            fields["language"] = language
        content_type, body = multipart(fields, "file", filename, call.mime_type, call.audio)
        response = self._send(base, "/audio/transcriptions", secret, content_type, body, call.priority, budget,
                              require_local=call.require_local, accept="application/json")
        status = response.status
        raw = self._read(response, MAX_JSON_BYTES)
        try:
            payload: Any = json.loads(raw)
        except Exception:
            raise invalid(status) from None
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise invalid(status)
        detected = payload.get("language")
        return TranscribeReply(text=payload["text"].strip(),
                               language=detected if isinstance(detected, str) else call.language)

    def check_speak(self, language: str, voice: str | None) -> None:
        """A voice OpenAI does not offer is refused with `client`, before any I/O."""
        if voice is None or voice not in OPENAI_VOICES:
            raise _client()

    def speak(self, call: SpeakCall, budget: Budget) -> SpeakReply:
        base, secret = self._configured()
        self.check_speak(call.language, call.voice)
        if not 1 <= len(call.text) <= MAX_SPEAK_CHARS or not call.model_name:
            raise _client()
        body = json.dumps({"model": call.model_name, "input": call.text, "voice": call.voice,
                           "response_format": "wav"}).encode()
        response = self._send(base, "/audio/speech", secret, "application/json", body, call.priority, budget,
                              require_local=call.require_local, accept="audio/wav")
        status = response.status
        audio = self._read(response, MAX_AUDIO_BYTES)
        if not audio:
            raise invalid(status)
        return SpeakReply(audio=audio, mime_type="audio/wav", cost_tnd=None)

    def close(self) -> None:
        """Nothing to release: the client keeps no connection between calls."""
