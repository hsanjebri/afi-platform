"""voice LiveKit adapter: the thin RoomPort over the LiveKit rtc SDK (to_confirm, untested in CI).

The SDK is imported only inside functions, so importing this module (and the voice contract) never needs the
`livekit` packages. The adapter holds no judgment: it forwards audio, data and disconnects to the sink, and sends
what the room loop asks. All of it runs on the event loop thread.
"""
import asyncio
from typing import Any

from kernel.telemetry import get_logger
from modules.voice import contract as voice

logger = get_logger("voice")

SAMPLE_RATE = 16000  # the rate asked of the SDK for incoming audio (to_confirm)
FINAL_PUBLISH_TIMEOUT_S = 2.0
_MISSING = "the LiveKit SDK is not installed: install the `.[voice]` extra (livekit, livekit-agents)"


def _rtc() -> Any:
    try:
        from livekit import rtc
    except ImportError as error:
        raise voice.VoiceError(_MISSING) from error
    return rtc


class LiveKitRoom:
    """RoomPort over a connected `rtc.Room`."""

    def __init__(self, room: Any) -> None:
        self._room = room
        self._sink: voice.RoomSink | None = None
        self._closed = False
        self._closed_event = asyncio.Event()
        self._readers: dict[str, tuple[Any, Any]] = {}  # identity -> (track, reader task)
        self._streams: dict[str, Any] = {}
        self._source: Any = None
        self._source_rate = 0
        self._shutdown_task: asyncio.Task | None = None

    def attach(self, sink: voice.RoomSink) -> None:
        self._sink = sink
        self._room.on("track_subscribed", self._on_track)
        self._room.on("data_received", self._on_data)
        self._room.on("participant_disconnected", self._on_left)
        self._room.on("disconnected", lambda *_: self._closed_event.set())
        for participant in self._room.remote_participants.values():  # tracks subscribed before attach
            for publication in participant.track_publications.values():
                if publication.track is not None:
                    self._start_reader(participant.identity, publication.track)

    def _on_track(self, track: Any, publication: Any, participant: Any) -> None:
        if track.kind == _rtc().TrackKind.KIND_AUDIO:
            self._start_reader(participant.identity, track)

    def _start_reader(self, identity: str, track: Any) -> None:
        stream = _rtc().AudioStream(track, sample_rate=SAMPLE_RATE, num_channels=1)
        self._streams[identity] = stream
        self._readers[identity] = (track, asyncio.ensure_future(self._read(identity, stream)))

    async def _read(self, identity: str, stream: Any) -> None:
        async for event in stream:
            if self._sink is not None:
                self._sink.on_audio(identity, bytes(event.frame.data), SAMPLE_RATE)

    def _on_data(self, packet: Any) -> None:
        if self._sink is not None and packet.participant is not None:
            self._sink.on_data(packet.participant.identity, packet.topic or "", bytes(packet.data))

    def _on_left(self, participant: Any) -> None:
        reader = self._readers.pop(participant.identity, None)
        self._streams.pop(participant.identity, None)
        if reader is not None:
            reader[1].cancel()
        if self._sink is not None:
            self._sink.on_participant_left(participant.identity)

    def discard_buffered_audio(self) -> None:
        for identity, (track, task) in list(self._readers.items()):
            task.cancel()
            old = self._streams.get(identity)
            if old is not None:
                asyncio.ensure_future(old.aclose())
            self._start_reader(identity, track)

    async def send_data(self, topic: str, payload: bytes) -> None:
        if self._closed:
            raise voice.TransportClosed("closed")
        await self._room.local_participant.publish_data(payload, reliable=True, topic=topic)

    async def play_frame(self, pcm: bytes, sample_rate: int) -> None:
        if self._closed:
            raise voice.TransportClosed("closed")
        rtc = _rtc()
        if self._source is None:
            self._source = rtc.AudioSource(sample_rate, 1)
            self._source_rate = sample_rate
            track = rtc.LocalAudioTrack.create_audio_track("afi-voice", self._source)
            await self._room.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
            if self._closed:
                raise voice.TransportClosed("closed")
        if sample_rate != self._source_rate:
            raise voice.PublishFailed("the audio rate changed within a session")
        frame = rtc.AudioFrame(data=pcm, sample_rate=sample_rate, num_channels=1,
                               samples_per_channel=len(pcm) // 2)
        await self._source.capture_frame(frame)

    def close(self, final: tuple[str, bytes] | None = None) -> None:
        if self._closed:
            return
        self._closed = True  # from here on every send refuses
        self._shutdown_task = asyncio.ensure_future(self._shutdown(final))

    async def _shutdown(self, final: tuple[str, bytes] | None) -> None:
        try:
            if final is not None:
                try:
                    await asyncio.wait_for(
                        self._room.local_participant.publish_data(final[1], reliable=True, topic=final[0]),
                        FINAL_PUBLISH_TIMEOUT_S)
                except Exception as error:
                    logger.warning("final message not sent error=%s", type(error).__name__)
            for _, task in self._readers.values():
                task.cancel()
            try:
                await self._room.disconnect()
            except Exception as error:
                logger.warning("disconnect failed error=%s", type(error).__name__)
        finally:
            self._closed_event.set()

    async def wait_closed(self) -> None:
        await self._closed_event.wait()


async def livekit_entrypoint(ctx: Any) -> None:
    """The livekit-agents job entry point: connect for audio only, then run one voice session."""
    try:
        from livekit.agents import AutoSubscribe
    except ImportError as error:
        raise voice.VoiceError(_MISSING) from error
    from modules.voice import room as room_module
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    await room_module.run_room(LiveKitRoom(ctx.room))
