"""A fake RoomPort for the room tests: frames and data are delivered to the sink synchronously, and every send is
scriptable (complete, raise, wait cancellably, or swallow the cancellation until released). "Delivery" is an
append to `delivered`, attempted only at the end of a send, and refused once the port is closed."""
import asyncio
import json
from typing import Any

from modules.voice import contract as voice

FRAME = "frame"  # the key of play_frame calls in scripts and events


class FakeRoom:
    def __init__(self) -> None:
        self.sink: voice.RoomSink | None = None
        self.delivered: list[tuple[str, bytes]] = []  # (topic or "frame", payload)
        self.events: list[tuple[str, ...]] = []  # ("cancelled", key), ("closed",), ("refused_after_close", key), ...
        self.attempts: list[str] = []  # the key of every send_data / play_frame call, in order
        self.closed = False
        self.confirm_close = True  # False: close() never resolves wait_closed (a port that hangs on disconnect)
        self.close_calls = 0
        self.close_error: BaseException | None = None  # close() raises it (after the port is marked closed)
        self.discard_calls = 0
        self.closed_event = asyncio.Event()
        self._scripts: dict[str, list[Any]] = {}
        self._gates: dict[str, asyncio.Event] = {}

    # ---- scripting ----

    def script(self, key: str, *behaviors: Any) -> None:
        """The next sends on `key` (a topic, or FRAME) behave in order; after that they complete.
        A behavior is "complete", "wait" (until gate(key) is set, cancellable), "swallow" (cancellation is
        swallowed, the send waits until gate(key) is set, then attempts its delivery), or an exception to raise."""
        self._scripts.setdefault(key, []).extend(behaviors)

    def gate(self, key: str) -> asyncio.Event:
        return self._gates.setdefault(key, asyncio.Event())

    def release(self, key: str) -> None:
        self.gate(key).set()

    # ---- the transport side: calls the sink synchronously ----

    def attach(self, sink: voice.RoomSink) -> None:
        self.sink = sink

    def deliver_audio(self, participant: str, pcm: bytes, sample_rate: int = 16000) -> None:
        assert self.sink is not None
        self.sink.on_audio(participant, pcm, sample_rate)

    def deliver_data(self, participant: str, topic: str, payload: dict | bytes) -> None:
        assert self.sink is not None
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.sink.on_data(participant, topic, data)

    def leave(self, participant: str) -> None:
        assert self.sink is not None
        self.sink.on_participant_left(participant)

    def transport_disconnects(self) -> None:
        """The remote side dropped the transport: wait_closed resolves without close() having been called."""
        self.closed_event.set()

    # ---- RoomPort ----

    def discard_buffered_audio(self) -> None:
        self.discard_calls += 1

    async def send_data(self, topic: str, payload: bytes) -> None:
        await self._send(topic, topic, payload)

    async def play_frame(self, pcm: bytes, sample_rate: int) -> None:
        await self._send(FRAME, FRAME, pcm)

    async def _send(self, key: str, label: str, payload: bytes) -> None:
        if self.closed:
            raise voice.TransportClosed("closed")
        self.attempts.append(key)
        queue = self._scripts.get(key)
        behavior = queue.pop(0) if queue else "complete"
        gate = self.gate(key)
        try:
            if behavior == "wait":
                await gate.wait()
            elif behavior == "swallow":
                while not gate.is_set():
                    try:
                        await gate.wait()
                    except asyncio.CancelledError:
                        self.events.append(("swallowed", key))
            elif isinstance(behavior, BaseException):
                raise behavior
        except asyncio.CancelledError:
            self.events.append(("cancelled", key))
            raise
        if self.closed:
            self.events.append(("refused_after_close", key))
            return
        self.delivered.append((label, payload))

    def close(self, final: tuple[str, bytes] | None = None) -> None:
        self.close_calls += 1
        if self.closed:
            return
        self.closed = True
        self.events.append(("closed",))
        if final is not None:
            self.delivered.append(final)
        if self.confirm_close:
            self.closed_event.set()
        if self.close_error is not None:
            raise self.close_error

    async def wait_closed(self) -> None:
        await self.closed_event.wait()

    # ---- inspection ----

    def messages(self, topic: str) -> list[dict]:
        return [json.loads(payload) for label, payload in self.delivered if label == topic]

    def topics(self) -> list[str]:
        return [label for label, _ in self.delivered]
