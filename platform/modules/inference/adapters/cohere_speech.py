"""Adapter for Cohere audio transcription over the module's own HTTP client.

From Cohere's API reference (docs.cohere.com, read 28 Nov 2026), to_confirm with the real key:
``POST https://api.cohere.com/v2/audio/transcriptions``, header ``Authorization: Bearer <key>``,
``multipart/form-data`` with ``model``, ``language`` (ISO 639-1) and ``file`` (flac, mp3, mpeg, mpga,
ogg or wav, 25 MB at most). The reply is ``{"text": "..."}``; there are no timestamps and no detected
language. Trial keys are limited to 5 transcription requests a minute (Cohere's rate-limit page).

A 429 or a 402 (rate or billing limit) is a `quota` failure: it is not retried, so the call goes at
once to the next model of the task (Azure ar-TN). The monthly quota is checked before any byte is
sent. Rules kept here: nothing is logged; no audio, text, key or header value is put in an
exception, which carries a kind and a status only.
"""
import json
from typing import Any

from pydantic import SecretStr

from modules.inference.adapters.base import (
    Budget,
    HttpClient,
    ProviderError,
    TranscribeCall,
    TranscribeReply,
)
from modules.inference.adapters.http_wire import invalid, multipart, status_error
from modules.inference.quota import MonthlyQuota

COHERE_TRANSCRIBE_URL = "https://api.cohere.com/v2/audio/transcriptions"
MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_JSON_BYTES = 1_048_576
# the languages each model is sent; anything else is refused before sending, so the next model takes it
MODEL_LANGUAGES: dict[str, frozenset[str]] = {
    "cohere-transcribe-arabic-07-2026": frozenset({"ar", "en"}),
}
_MIME_EXTENSION = {"audio/wav": "wav", "audio/x-wav": "wav", "audio/flac": "flac", "audio/mpeg": "mp3",
                   "audio/ogg": "ogg"}


def _client() -> ProviderError:
    return ProviderError("client")


def iso_language(locale: str | None) -> str | None:
    """`ar-TN` -> `ar`; `ar` -> `ar`; anything without a two-letter primary tag -> None."""
    if not locale:
        return None
    primary = locale.split("-", 1)[0].lower()
    return primary if len(primary) == 2 and primary.isascii() and primary.isalpha() else None


class CohereTranscribeAdapter:
    def __init__(self, http: HttpClient, api_key: SecretStr | None, quota: MonthlyQuota | None = None):
        self._http = http
        self._key = api_key if api_key is not None and api_key.get_secret_value().strip() else None
        self._quota = quota

    def __repr__(self) -> str:
        return "CohereTranscribeAdapter()"

    def _secret(self) -> str:
        if self._key is None:
            raise ProviderError("not_configured")
        secret = self._key.get_secret_value().strip()
        if "\r" in secret or "\n" in secret:
            raise ProviderError("not_configured")
        return secret

    def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply:
        secret = self._secret()
        extension = _MIME_EXTENSION.get(call.mime_type)
        if extension is None or not call.audio or len(call.audio) > MAX_AUDIO_BYTES:
            raise _client()
        language = iso_language(call.language)
        allowed = MODEL_LANGUAGES.get(call.model_name)
        if language is None or (allowed is not None and language not in allowed):
            raise _client()
        if self._quota is not None and not self._quota.try_acquire():
            raise ProviderError("quota")
        content_type, body = multipart({"model": call.model_name, "language": language}, "file",
                                       f"audio.{extension}", call.mime_type, call.audio)
        headers = {"Authorization": f"Bearer {secret}", "Content-Type": content_type, "Accept": "application/json"}
        try:
            response = self._http.post(COHERE_TRANSCRIBE_URL, headers, body, budget, require_local=call.require_local)
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("unexpected") from None
        status = response.status
        if not 200 <= status <= 299:
            response.close()
            if status in (402, 429):
                raise ProviderError("quota", status)
            raise status_error(status)
        try:
            with response:
                raw = response.read(MAX_JSON_BYTES)
        except ProviderError:
            raise
        except Exception:
            raise invalid(status) from None
        try:
            payload: Any = json.loads(raw)
        except Exception:
            raise invalid() from None
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise invalid()
        return TranscribeReply(text=payload["text"].strip(), language=call.language)

    def close(self) -> None:
        return None
