"""A deterministic in-process provider for tests and local demos.

It opens no socket, reads no file and never sleeps. The registry accepts provider `fake` only when
`INFERENCE_ALLOW_FAKE` is on (the default is off), which is checked by the service wiring, not here.

Behaviour per model name comes from a script, one entry per call: `ok`, `fail:<ErrorKind>` or
`reply:<text>`. Entries are consumed in order and the last one repeats; the default is `ok`.
Text, log-probabilities and embeddings derive from the sha256 of the call. When the last message
lists options as lines `[A] ...`, `[B] ...` (see `decisions.instruction`), `ok` answers a JSON
distribution over those labels, or log-probabilities when `top_logprobs` is requested; these
numbers describe a scripted choice among options and are not a business fact.
"""
import hashlib
import io
import json
import math
import re
import string
import wave
from collections.abc import Iterator
from typing import get_args

from modules.inference.adapters.base import (
    Budget, ChatCall, ChatReply, EmbedCall, EmbedReply, ErrorKind, ImageCall, ImageReply, ProviderError, SpeakCall,
    SpeakReply, StreamEvent, TranscribeCall, TranscribeReply,
)

_OPTION_LINE = re.compile(r"^\[([A-Z])\] ", re.MULTILINE)
_KINDS = frozenset(get_args(ErrorKind))


def _digest(*parts: str) -> bytes:
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.digest()


def _silent_wav() -> bytes:
    """100 ms of silence, 16 kHz, 16-bit, mono, built in memory."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


def _call_key(call: ChatCall) -> bytes:
    return _digest(call.model_name, *[f"{m.role}:{m.content}" for m in call.messages])


class FakeAdapter:
    supports_abort = True  # it never blocks; a call that starts after `budget.abort` is set is refused

    def __init__(self, script: dict[str, list[str]] | None = None):
        self._script = {name: list(steps) for name, steps in (script or {}).items()}
        self._position: dict[str, int] = {}
        self.calls: list[tuple[str, str, Budget, bool]] = []

    @staticmethod
    def _check_abort(budget: Budget) -> None:
        if budget.abort is not None and budget.abort.is_set():
            raise ProviderError("preempted")

    def _next(self, model_name: str) -> str:
        steps = self._script.get(model_name)
        if not steps:
            return "ok"
        index = self._position.get(model_name, 0)
        self._position[model_name] = index + 1
        return steps[min(index, len(steps) - 1)]

    def _behaviour(self, model_name: str) -> tuple[str, str]:
        step = self._next(model_name)
        if step == "ok":
            return "ok", ""
        if step.startswith("fail:"):
            kind = step[len("fail:"):]
            if kind not in _KINDS:
                raise ValueError("unknown error kind in the fake script")
            raise ProviderError(kind)  # type: ignore[arg-type]
        if step.startswith("reply:"):
            return "reply", step[len("reply:"):]
        raise ValueError("unknown fake script entry")

    @staticmethod
    def _labels_in(call: ChatCall) -> list[str]:
        found = _OPTION_LINE.findall(call.messages[-1].content) if call.messages else []
        return found if found == list(string.ascii_uppercase[:len(found)]) else []

    @staticmethod
    def _weights(key: bytes, n: int) -> list[float]:
        raw = [1 + key[i % len(key)] for i in range(n)]
        total = sum(raw)
        return [r / total for r in raw]

    def chat(self, call: ChatCall, budget: Budget) -> ChatReply:
        self.calls.append(("chat", call.model_name, budget, call.require_local))
        self._check_abort(budget)
        kind, text = self._behaviour(call.model_name)
        key = _call_key(call)
        tokens = len(call.messages)
        if kind == "reply":
            return ChatReply(text=text, input_tokens=tokens, output_tokens=max(1, len(text.split())))
        lbls = self._labels_in(call)
        if lbls:
            weights = self._weights(key, len(lbls))
            if call.top_logprobs is not None:
                top = {label: math.log(w) for label, w in zip(lbls, weights)}
                best = lbls[max(range(len(lbls)), key=lambda i: (weights[i], -i))]
                return ChatReply(text=best, input_tokens=tokens, output_tokens=1, top_logprobs=[top])
            body = json.dumps({label: round(w, 6) for label, w in zip(lbls, weights)})
            return ChatReply(text=body, input_tokens=tokens, output_tokens=len(lbls))
        return ChatReply(text=f"fake-{key.hex()[:16]}", input_tokens=tokens, output_tokens=1)

    def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]:
        self.calls.append(("chat_stream", call.model_name, budget, call.require_local))
        self._check_abort(budget)
        kind, text = self._behaviour(call.model_name)
        whole = text if kind == "reply" else f"fake-{_call_key(call).hex()[:16]}"
        third = max(1, len(whole) // 3)
        parts = [whole[:third], whole[third:2 * third], whole[2 * third:]]
        for part in parts:
            yield StreamEvent(text=part)
        yield StreamEvent(done=True, input_tokens=len(call.messages), output_tokens=3)

    def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply:
        self.calls.append(("embed", call.model_name, budget, call.require_local))
        self._check_abort(budget)
        kind, _ = self._behaviour(call.model_name)
        vectors = []
        for text in call.texts:
            seed = _digest(call.model_name, text)
            vectors.append([(seed[i % len(seed)] / 127.5) - 1.0 for i in range(call.dimensions)])
        return EmbedReply(vectors=vectors, input_tokens=len(call.texts))

    def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply:
        self.calls.append(("transcribe", call.model_name, budget, call.require_local))
        self._check_abort(budget)
        kind, text = self._behaviour(call.model_name)
        return TranscribeReply(text=text if kind == "reply" else "fake transcript", language=call.language)

    def speak(self, call: SpeakCall, budget: Budget) -> SpeakReply:
        self.calls.append(("speak", call.model_name, budget, call.require_local))
        self._check_abort(budget)
        self._behaviour(call.model_name)
        return SpeakReply(audio=_silent_wav(), mime_type="audio/wav")

    def check_speak(self, language: str, voice: str | None) -> None:
        return None

    def read_image(self, call: ImageCall, budget: Budget) -> ImageReply:
        self.calls.append(("read_image", call.model_name, budget, call.require_local))
        kind, text = self._behaviour(call.model_name)
        page = text if kind == "reply" else "fake page text"
        return ImageReply(text=page, input_tokens=1, output_tokens=max(1, len(page.split())))

    def close(self) -> None:
        return None
