"""Adapter for Azure speech services over the module's own HTTP client.

STATED ASSUMPTION, every shape below is to_confirm by whoever holds the real key. No live
service was available when this was written. The adapter assumes:

* Short-audio recognition: ``POST https://{region}.stt.speech.microsoft.com/speech/recognition/
  conversation/cognitiveservices/v1?language={locale}&format=simple``, header
  ``Ocp-Apim-Subscription-Key``, ``Content-Type: audio/wav; codecs=audio/pcm; samplerate={rate}``,
  body the WAV. Reply JSON ``RecognitionStatus`` (``Success`` with ``DisplayText`` and
  ``Duration`` in 100 ns ticks; ``NoMatch``, ``InitialSilenceTimeout`` and ``BabbleTimeout`` mean
  no text).
* Speech synthesis: ``POST https://{region}.tts.speech.microsoft.com/cognitiveservices/v1`` with
  an SSML body and ``X-Microsoft-OutputFormat: riff-16khz-16bit-mono-pcm``; the reply is a WAV.
* The accepted input rates are 8000 and 16000 Hz. There is no resampling: the rate declared is
  the one read from the WAV header.

Rules kept here: nothing is logged; no audio, text, key or header value is put in an exception,
which carries a kind and a status only; everything is checked before any byte is sent.
"""
import io
import json
import re
import wave
from typing import Any
from xml.sax.saxutils import escape

from pydantic import SecretStr

from modules.inference.adapters.base import (
    Budget,
    HttpClient,
    ProviderError,
    SpeakCall,
    SpeakReply,
    TranscribeCall,
    TranscribeReply,
)
from modules.inference.adapters.openai_compat import _invalid, _status_error

AZURE_STT_RATES: frozenset[int] = frozenset({8000, 16000})  # to_confirm
MAX_JSON_BYTES = 1_048_576
MAX_AUDIO_BYTES = 4_194_304
_REGION = re.compile(r"^[a-z0-9]{2,32}$")
_LOCALE = re.compile(r"^[a-z]{2,3}-[A-Z]{2}$")
_VOICE = re.compile(r"^[a-z]{2,3}-[A-Z]{2}-[A-Za-z]+Neural$")
_NO_TEXT = frozenset({"NoMatch", "InitialSilenceTimeout", "BabbleTimeout"})


def _client() -> ProviderError:
    return ProviderError("client")


def _wav_rate(audio: bytes) -> int:
    """The sample rate of a mono 16-bit PCM WAV, read from its header, or a refusal."""
    try:
        with wave.open(io.BytesIO(audio), "rb") as clip:
            channels, width, rate = clip.getnchannels(), clip.getsampwidth(), clip.getframerate()
    except (wave.Error, EOFError):
        raise _client() from None
    if channels != 1 or width != 2 or rate not in AZURE_STT_RATES:
        raise _client()
    return rate


class AzureSpeechAdapter:
    def __init__(self, region: str | None, http: HttpClient, api_key: SecretStr | None):
        self._region = region.strip() if region and region.strip() else None
        self._http = http
        self._key = api_key if api_key is not None and api_key.get_secret_value().strip() else None

    def __repr__(self) -> str:
        return "AzureSpeechAdapter()"

    def _configured(self) -> tuple[str, str]:
        if self._region is None or self._key is None:
            raise ProviderError("not_configured")
        secret = self._key.get_secret_value().strip()
        if "\r" in secret or "\n" in secret:
            raise ProviderError("not_configured")
        if not _REGION.match(self._region):
            raise _client()
        return self._region, secret

    def _send(self, url: str, headers: dict[str, str], body: bytes, budget: Budget, *,
              require_local: bool, max_bytes: int) -> bytes:
        try:
            response = self._http.post(url, headers, body, budget, require_local=require_local)
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("unexpected") from None
        status = response.status
        if not 200 <= status <= 299:
            response.close()
            raise _status_error(status)
        try:
            with response:
                return response.read(max_bytes)
        except ProviderError:
            raise
        except Exception:
            raise _invalid(status) from None

    def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply:
        region, secret = self._configured()
        if call.mime_type != "audio/wav":
            raise _client()
        rate = _wav_rate(call.audio)
        locale = call.language
        if locale is None or not _LOCALE.match(locale):
            raise _client()
        url = (f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/"
               f"cognitiveservices/v1?language={locale}&format=simple")
        headers = {
            "Ocp-Apim-Subscription-Key": secret,
            "Content-Type": f"audio/wav; codecs=audio/pcm; samplerate={rate}",
            "Accept": "application/json",
        }
        raw = self._send(url, headers, call.audio, budget, require_local=call.require_local,
                         max_bytes=MAX_JSON_BYTES)
        try:
            payload: Any = json.loads(raw)
        except Exception:
            raise _invalid() from None
        if not isinstance(payload, dict):
            raise _invalid()
        status = payload.get("RecognitionStatus")
        if status in _NO_TEXT:
            return TranscribeReply(text="", language=locale)
        if status != "Success":
            raise _invalid()
        text = payload.get("DisplayText")
        if not isinstance(text, str):
            raise _invalid()
        ticks = payload.get("Duration", 0)
        if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 0:
            raise _invalid()
        return TranscribeReply(text=text, language=locale, audio_ms=ticks // 10_000)

    def check_speak(self, language: str, voice: str | None) -> None:
        """The voice and locale this engine can speak; refused with `client`, before any I/O."""
        if voice is None or not _VOICE.match(voice) or not _LOCALE.match(language):
            raise _client()

    def speak(self, call: SpeakCall, budget: Budget) -> SpeakReply:
        region, secret = self._configured()
        self.check_speak(call.language, call.voice)
        voice = call.voice
        ssml = (f"<speak version='1.0' xml:lang='{call.language}'><voice name='{voice}'>"
                f"{escape(call.text)}</voice></speak>")
        headers = {
            "Ocp-Apim-Subscription-Key": secret,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
            "User-Agent": "afi-platform",
        }
        audio = self._send(f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1", headers,
                           ssml.encode("utf-8"), budget, require_local=call.require_local,
                           max_bytes=MAX_AUDIO_BYTES)
        if not audio.startswith(b"RIFF"):
            raise _invalid()
        return SpeakReply(audio=audio, mime_type="audio/wav")

    def close(self) -> None:
        return None
