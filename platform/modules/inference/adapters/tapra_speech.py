"""Adapter for Tapra speech synthesis (derja, Arabizi and French, the Tunisian way).

STATED ASSUMPTION, every shape below is to_confirm by whoever holds the real key. It comes from
Tapra's API reference read on 2026-11-28: ``POST https://api.tapra.tn/v1/audio/speech`` as
``multipart/form-data`` with ``Authorization: Bearer tapra_sk_live_…`` and the fields ``input`` (1 to
5,000 characters), ``model`` (``tapra-speak-v1`` or ``tapra-speak-flash-v1``), ``voice``,
``language=aeb``, ``numbers=derja``, ``response_format=wav`` and ``sample_rate``. The reply is a WAV;
``X-Tapra-Cost-Tnd`` and ``X-Tapra-Balance-Tnd`` carry the cost and the balance in Tunisian dinars.
Errors are 401/403 (auth), 402 (balance used up), 413 (input too long), 429 (with ``Retry-After``)
and 5xx.

Rules kept here: nothing is logged; no audio, text, voice, key or header value is put in an
exception, which carries a kind, a status and a retry delay only; everything is checked before any
byte is sent. A Tapra error body is never read: it is neither data nor an instruction.
"""
import io
import re
import secrets
import wave
from decimal import Decimal, InvalidOperation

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

TAPRA_BASE_URL = "https://api.tapra.tn"
TAPRA_MAX_INPUT_CHARS = 5_000
TAPRA_MODELS = frozenset({"tapra-speak-v1", "tapra-speak-flash-v1"})
TAPRA_VOICES = frozenset({
    "youssef", "karim", "anis", "hamza", "mehdi", "walid",
    "zeineb", "sarra", "rim", "mariem", "ines",
})
TAPRA_LOCALES = {"ar-TN": "aeb"}  # the only locale Tapra is sent
TAPRA_SAMPLE_RATE = 16_000        # one of voice.SPEECH_RATES
MAX_AUDIO_BYTES = 4_194_304
COST_HEADER = "x-tapra-cost-tnd"
BALANCE_HEADER = "x-tapra-balance-tnd"
READ_HEADERS = frozenset({"retry-after", COST_HEADER, BALANCE_HEADER})
_TND = re.compile(r"^[0-9]{1,7}(?:\.[0-9]{1,3})?$")
_SECONDS = re.compile(r"^[0-9]{1,5}$")


def _client() -> ProviderError:
    return ProviderError("client")


def _invalid(status: int | None = None, cost: Decimal | None = None,
             balance: Decimal | None = None) -> ProviderError:
    return ProviderError("invalid_response", status, cost_tnd=cost, balance_tnd=balance)


def parse_tnd(value: str | None) -> Decimal | None:
    """A TND amount as the header shows it: up to 7 integer digits, up to 3 decimals."""
    if value is None or not _TND.fullmatch(value):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:  # pragma: no cover - the pattern already excludes this
        return None


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a `Retry-After` header; an HTTP date or anything else is None."""
    if value is None or not _SECONDS.fullmatch(value):
        return None
    return float(value)


def _wav_ok(audio: bytes) -> bool:
    """A mono 16-bit 16 kHz WAV that carries every frame its header declares: a header alone is silence."""
    try:
        with wave.open(io.BytesIO(audio), "rb") as clip:
            if (clip.getnchannels() != 1 or clip.getsampwidth() != 2
                    or clip.getframerate() != TAPRA_SAMPLE_RATE):
                return False
            frames = clip.getnframes()
            if frames <= 0:
                return False
            return len(clip.readframes(frames)) == frames * clip.getsampwidth() * clip.getnchannels()
    except (wave.Error, EOFError):
        return False


def _multipart(fields: list[tuple[str, str]]) -> tuple[str, bytes]:
    """A multipart body and its boundary; a boundary found inside a value is refused."""
    boundary = secrets.token_hex(16)
    if any(boundary in value for _, value in fields):
        raise _client()
    chunks = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in fields
    ]
    chunks.append(f"--{boundary}--\r\n")
    return boundary, "".join(chunks).encode("utf-8")


class TapraSpeechAdapter:
    def __init__(self, api_key: SecretStr | None, http: HttpClient, *, base_url: str = TAPRA_BASE_URL):
        self._key = api_key if api_key is not None and api_key.get_secret_value().strip() else None
        self._http = http
        self._base_url = base_url.rstrip("/")

    def __repr__(self) -> str:
        return "TapraSpeechAdapter()"

    def _secret(self) -> str:
        if self._key is None:
            raise ProviderError("not_configured")
        secret = self._key.get_secret_value().strip()
        if "\r" in secret or "\n" in secret:
            raise ProviderError("not_configured")
        return secret

    def check_speak(self, language: str, voice: str | None) -> None:
        """Only `ar-TN` and one of Tapra's voices; refused with `client`, before any I/O."""
        if language not in TAPRA_LOCALES or voice not in TAPRA_VOICES:
            raise _client()

    def speak(self, call: SpeakCall, budget: Budget) -> SpeakReply:
        secret = self._secret()
        self.check_speak(call.language, call.voice)
        if call.model_name not in TAPRA_MODELS:
            raise _client()
        if not 1 <= len(call.text) <= TAPRA_MAX_INPUT_CHARS:
            raise _client()
        boundary, body = _multipart([
            ("input", call.text),
            ("model", call.model_name),
            ("voice", call.voice or ""),
            ("language", TAPRA_LOCALES[call.language]),
            ("numbers", "derja"),
            ("response_format", "wav"),
            ("sample_rate", str(TAPRA_SAMPLE_RATE)),
        ])
        headers = {
            "Authorization": f"Bearer {secret}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "afi-platform",
        }
        try:
            response = self._http.post(f"{self._base_url}/v1/audio/speech", headers, body, budget,
                                       require_local=call.require_local, read_headers=READ_HEADERS)
        except ProviderError:
            raise
        except Exception:  # noqa: BLE001 - any client surprise is a kind, never a message
            raise ProviderError("unexpected") from None
        status = response.status
        if not 200 <= status <= 299:
            error = _status_error(status, response)
            response.close()
            raise error
        cost: Decimal | None = None
        balance: Decimal | None = None
        try:
            with response:
                cost = parse_tnd(response.header(COST_HEADER))
                balance = parse_tnd(response.header(BALANCE_HEADER))
                audio = response.read(MAX_AUDIO_BYTES)
        except ProviderError as exc:
            # The 2xx was billed before its body failed: keep the amounts on the error that travels.
            exc.cost_tnd, exc.balance_tnd = cost, balance
            raise
        except Exception:  # noqa: BLE001 - an unreadable body is a kind, never content
            raise _invalid(status, cost, balance) from None
        if not _wav_ok(audio):
            raise _invalid(status, cost, balance)
        return SpeakReply(audio=audio, mime_type="audio/wav", cost_tnd=cost, balance_tnd=balance)

    def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply:
        raise _client()

    def close(self) -> None:
        return None


def _status_error(status: int, response) -> ProviderError:
    if status in (401, 403):
        kind = "auth"
    elif status == 402:
        kind = "quota"
    elif status == 429:
        kind = "rate_limited"
    elif 400 <= status <= 499:
        kind = "client"
    elif 500 <= status <= 599:
        kind = "server"
    else:
        kind = "client"
    retry_after = parse_retry_after(response.header("retry-after")) if kind == "rate_limited" else None
    return ProviderError(kind, status, retry_after_s=retry_after)  # type: ignore[arg-type]
