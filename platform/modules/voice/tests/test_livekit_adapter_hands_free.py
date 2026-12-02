"""#91 U5: the hands-free LiveKit adapter over a fake SDK. No network and no real `livekit` package."""
import asyncio
import sys
import types

import pytest

from modules.voice import contract as voice
from modules.voice import livekit_adapter
from modules.voice.tests.hands_free_helpers import async_test


class Source:
    def __init__(self, rate, channels):
        self.cleared = 0
        self.frames = 0

    def clear_queue(self):
        self.cleared += 1

    async def capture_frame(self, frame):
        self.frames += 1


class Stream:
    def __init__(self, track, sample_rate, num_channels):
        self.track = track

    def __aiter__(self):
        return self

    async def __anext__(self):
        await asyncio.sleep(3600)

    async def aclose(self):
        pass


@pytest.fixture
def sdk(monkeypatch):
    rtc = types.ModuleType("livekit.rtc")
    rtc.TrackKind = types.SimpleNamespace(KIND_AUDIO="audio")
    rtc.TrackSource = types.SimpleNamespace(SOURCE_MICROPHONE="mic")
    rtc.TrackPublishOptions = lambda source: source
    rtc.AudioStream = Stream
    rtc.AudioSource = Source
    rtc.AudioFrame = lambda **kw: kw
    rtc.LocalAudioTrack = types.SimpleNamespace(create_audio_track=lambda name, source: (name, source))
    agents = types.ModuleType("livekit.agents")
    agents.AutoSubscribe = types.SimpleNamespace(AUDIO_ONLY="audio_only")
    package = types.ModuleType("livekit")
    package.rtc, package.agents = rtc, agents
    monkeypatch.setitem(sys.modules, "livekit", package)
    monkeypatch.setitem(sys.modules, "livekit.rtc", rtc)
    monkeypatch.setitem(sys.modules, "livekit.agents", agents)
    monkeypatch.setattr(livekit_adapter, "_HANDS_FREE", None)
    return rtc


class Publisher:
    async def publish_data(self, payload, reliable, topic):
        pass

    async def publish_track(self, track, options):
        pass


class Participant:
    def __init__(self, identity, roles=None):
        self.identity = identity
        self.attributes = {} if roles is None else {"roles": roles}
        self.track_publications = {}


class SdkRoom:
    def __init__(self, name="rassed-dg-abc", participants=()):
        self.name = name
        self.remote_participants = {p.identity: p for p in participants}
        self.local_participant = Publisher()
        self.handlers = {}
        self.disconnected = False

    def on(self, event, callback):
        self.handlers[event] = callback

    async def disconnect(self):
        self.disconnected = True


def test_room_name_and_roles_come_from_the_room_and_the_signed_attribute(sdk):
    room = livekit_adapter.LiveKitHandsFreeRoom(SdkRoom(participants=[
        Participant("dg", "director_general"), Participant("two", "director_general, procurement_officer"),
        Participant("none"), Participant("blank", "")]))
    assert room.room_name == "rassed-dg-abc"
    assert room.participant_roles("dg") == frozenset({"director_general"})
    assert room.participant_roles("two") == frozenset({"director_general", "procurement_officer"})
    assert room.participant_roles("none") == room.participant_roles("blank") == room.participant_roles("ghost") == frozenset()


@async_test
async def test_clear_playback_empties_the_sdk_queue(sdk):
    room = livekit_adapter.LiveKitHandsFreeRoom(SdkRoom())
    room.clear_playback()  # nothing to clear before anything was played: no error
    await room.play_frame(b"\x00\x00" * 320, 16000)
    room.clear_playback()
    room.clear_playback()
    assert room._source.cleared == 2 and room._source.frames == 1


@async_test
async def test_stop_listening_cancels_readers_and_ignores_new_tracks(sdk):
    sdk_room = SdkRoom()
    room = livekit_adapter.LiveKitHandsFreeRoom(sdk_room)
    room.attach(types.SimpleNamespace(on_audio=lambda *a: None, on_data=lambda *a: None,
                                      on_participant_left=lambda *a: None))
    track = types.SimpleNamespace(kind="audio")
    sdk_room.handlers["track_subscribed"](track, None, Participant("dg", "director_general"))
    (_, reader), = room._readers.values()
    room.stop_listening()
    room.stop_listening()  # idempotent
    await asyncio.sleep(0)
    assert reader.cancelled() and room._readers == {}
    sdk_room.handlers["track_subscribed"](track, None, Participant("dg", "director_general"))
    assert room._readers == {}  # the microphone is no longer read
    room.discard_buffered_audio()
    assert room._readers == {}


@async_test
async def test_closing_stops_the_microphone_and_disconnects(sdk):
    sdk_room = SdkRoom()
    room = livekit_adapter.LiveKitHandsFreeRoom(sdk_room)
    room.close(final=("afi.voice.status", b"{}"))
    await asyncio.wait_for(room.wait_closed(), 5)
    assert sdk_room.disconnected and room._listening is False


@async_test
async def test_remove_participant_uses_the_remover_and_swallows_its_failure(sdk):
    calls = []

    async def remover(room, identity):
        calls.append((room, identity))
        if identity == "bad":
            raise RuntimeError("server down")

    room = livekit_adapter.LiveKitHandsFreeRoom(SdkRoom(), remover=remover)
    room.remove_participant("intruder")
    room.remove_participant("bad")
    await asyncio.gather(*room._removals)
    assert calls == [("rassed-dg-abc", "intruder"), ("rassed-dg-abc", "bad")]
    livekit_adapter.LiveKitHandsFreeRoom(SdkRoom()).remove_participant("x")  # no remover: a no-op


def ctx_for(name, sdk_room=None):
    connected = []

    async def connect(auto_subscribe):
        connected.append(auto_subscribe)

    return types.SimpleNamespace(job=types.SimpleNamespace(room=types.SimpleNamespace(name=name)),
                                 room=sdk_room or SdkRoom(name), connect=connect, connected=connected)


@async_test
async def test_a_dg_room_runs_the_hands_free_session_with_the_registered_responder(sdk, monkeypatch):
    from modules.voice import hands_free
    seen = {}

    async def fake_run(port, *, config, responder, on_admitted=None, **kw):
        seen.update(port=port, config=config, responder=responder, on_admitted=on_admitted)

    monkeypatch.setattr(hands_free, "run_hands_free_room", fake_run)
    admitted = []

    def respond(request):
        raise AssertionError("not called here")

    voice.register_hands_free(lambda: voice.HandsFreeBinding(respond, admitted.append))
    ctx = ctx_for("rassed-dg-abc")
    await voice.livekit_entrypoint(ctx)
    assert ctx.connected == ["audio_only"]
    assert isinstance(seen["port"], livekit_adapter.LiveKitHandsFreeRoom)
    assert seen["responder"] is respond and seen["config"] == voice.HandsFreeConfig()
    seen["on_admitted"]("dg")
    assert admitted == ["dg"]


@async_test
async def test_a_dg_room_without_a_registered_responder_is_not_joined(sdk):
    ctx = ctx_for("rassed-dg-abc")
    await voice.livekit_entrypoint(ctx)
    assert ctx.connected == []  # never falls back to the placeholder responder


@async_test
async def test_other_rooms_keep_the_existing_path(sdk, monkeypatch):
    from modules.voice import room as room_module
    ran = []

    async def fake_run_room(port, **kw):
        ran.append(port)

    monkeypatch.setattr(room_module, "run_room", fake_run_room)
    voice.register_hands_free(lambda: pytest.fail("a visitor room must not use the hands-free responder"))
    for name in ("dalila-visitor-1", "", "xrassed-dg-1"):
        ctx = ctx_for(name)
        await voice.livekit_entrypoint(ctx)
        assert ctx.connected == ["audio_only"]
    assert len(ran) == 3 and all(type(port) is livekit_adapter.LiveKitRoom for port in ran)
