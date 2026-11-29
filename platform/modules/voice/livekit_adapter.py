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


class LiveKitHandsFreeRoom(LiveKitRoom):
    """The hands-free port (#91) over a connected `rtc.Room`: also the room name, the roles the signed token gave each
    participant (its `roles` attribute, which a client cannot set), the playback queue, and the microphone."""

    def __init__(self, room: Any, *, remover: Any = None) -> None:
        super().__init__(room)
        self._listening = True
        self._remover = remover  # async (room name, identity) -> None, or None: refused participants are only ignored
        self._removals: set[asyncio.Task] = set()

    @property
    def room_name(self) -> str:
        return str(self._room.name or "")

    def participant_roles(self, participant: str) -> frozenset[str]:
        for remote in self._room.remote_participants.values():
            if remote.identity == participant:
                raw = (getattr(remote, "attributes", None) or {}).get("roles", "")
                return frozenset(role.strip() for role in str(raw).split(",") if role.strip())
        return frozenset()

    def clear_playback(self) -> None:
        if self._source is not None:
            self._source.clear_queue()  # the audio already handed to the SDK stops now

    def stop_listening(self) -> None:
        self._listening = False
        for _, task in self._readers.values():
            task.cancel()
        self._readers.clear()
        self._streams.clear()

    def _start_reader(self, identity: str, track: Any) -> None:
        if self._listening:
            super()._start_reader(identity, track)

    def remove_participant(self, participant: str) -> None:
        if self._remover is None:
            return
        task = asyncio.ensure_future(self._remove(participant))
        self._removals.add(task)
        task.add_done_callback(self._removals.discard)

    async def _remove(self, participant: str) -> None:
        try:
            await self._remover(self.room_name, participant)
        except Exception as error:
            logger.warning("participant removal failed error=%s", type(error).__name__)

    async def _shutdown(self, final: tuple[str, bytes] | None) -> None:
        self.stop_listening()
        await super()._shutdown(final)


def _livekit_remover(settings: Any) -> Any:
    """Removes a participant through the LiveKit server API, with the worker's own key; None without `livekit-api`."""
    try:
        from livekit import api
    except ImportError:
        return None
    if not (settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret):
        return None

    async def remove(room: str, identity: str) -> None:
        client = api.LiveKitAPI(settings.livekit_url, settings.livekit_api_key.get_secret_value(),
                                settings.livekit_api_secret.get_secret_value())
        try:
            await client.room.remove_participant(api.RoomParticipantIdentity(room=room, identity=identity))
        finally:
            await client.aclose()

    return remove


_HANDS_FREE: voice.HandsFreeFactory | None = None


def register_hands_free(factory: voice.HandsFreeFactory | None) -> None:
    """The composition root (`app.voice_agent`) says how a hands-free room is answered: voice never imports a product."""
    global _HANDS_FREE
    _HANDS_FREE = factory


def _room_name_of(ctx: Any) -> str:
    job_room = getattr(getattr(ctx, "job", None), "room", None)
    return str(getattr(job_room, "name", None) or getattr(getattr(ctx, "room", None), "name", "") or "")


async def livekit_entrypoint(ctx: Any) -> None:
    """The livekit-agents job entry point: connect for audio only, then run one voice session. A `rassed-dg-` room is
    the Director General's hands-free session (#91); every other room is the consent-first session, unchanged."""
    try:
        from livekit.agents import AutoSubscribe
    except ImportError as error:
        raise voice.VoiceError(_MISSING) from error
    from modules.voice import room as room_module
    config = voice.HandsFreeConfig()
    if _room_name_of(ctx).startswith(config.room_prefix):
        await _hands_free(ctx, config, AutoSubscribe)
        return
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    await room_module.run_room(LiveKitRoom(ctx.room))


async def _hands_free(ctx: Any, config: voice.HandsFreeConfig, auto_subscribe: Any) -> None:
    from modules.voice import hands_free
    from modules.voice.settings import get_voice_settings
    factory = _HANDS_FREE
    if factory is None:  # nobody said how to answer: the worker does not join (fail closed)
        logger.warning("hands-free room refused: no responder registered")
        return
    binding = factory()
    await ctx.connect(auto_subscribe=auto_subscribe.AUDIO_ONLY)
    room = LiveKitHandsFreeRoom(ctx.room, remover=_livekit_remover(get_voice_settings()))
    await hands_free.run_hands_free_room(room, config=config, responder=binding.responder,
                                         on_admitted=binding.on_admitted)
