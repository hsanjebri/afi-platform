"""Shared fixtures for the hands-free tests (#91): a fake room port that knows roles, and a rig that runs a session."""
import asyncio
import functools
import json

from modules.voice import contract as voice
from modules.voice.audio import split_frames
from modules.voice.hands_free import TOPIC_INTERRUPT, HandsFreeSession
from modules.voice.room import TOPIC_CONSENT, State
from modules.voice.tests.audio_gen import silence, tone, utterance
from modules.voice.tests.fake_room import FakeRoom

DG = "dg-identity"
OFFICER = "officer-identity"
SECOND_DG = "second-dg-identity"
ROOM = "rassed-dg-0123456789ab"
CONSENT = {"consent": True, "notice_version": "v1"}


class FakeHandsFreeRoom(FakeRoom):
    """The room port of hands-free voice: roles come from the signed token, so a test states them."""

    def __init__(self, name: str = ROOM, roles: dict[str, set[str]] | None = None) -> None:
        super().__init__()
        self.room_name = name
        self.roles = {DG: {"director_general"}, OFFICER: {"procurement_officer"}, SECOND_DG: {"director_general"}}
        self.roles.update(roles or {})
        self.cleared = 0
        self.listening_stopped = 0
        self.removed: list[str] = []

    def participant_roles(self, participant: str) -> frozenset[str]:
        return frozenset(self.roles.get(participant, ()))

    def clear_playback(self) -> None:
        self.cleared += 1
        self.events.append(("cleared",))

    def stop_listening(self) -> None:
        self.listening_stopped += 1

    def remove_participant(self, participant: str) -> None:
        self.removed.append(participant)


def async_test(fn):
    """Run an async test body on its own loop (the suite has no async plugin); fixtures pass through."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        asyncio.run(fn(*args, **kwargs))
    return wrapper


async def until(pred, timeout: float = 5.0) -> None:
    end = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not reached within the bound")
        await asyncio.sleep(0.01)


class Rig:
    def __init__(self, room: FakeHandsFreeRoom, task: asyncio.Task) -> None:
        self.room, self.task = room, task

    @property
    def sink(self) -> HandsFreeSession:
        assert isinstance(self.room.sink, HandsFreeSession)
        return self.room.sink

    async def consent(self, who: str = DG) -> None:
        self.room.deliver_data(who, TOPIC_CONSENT, CONSENT)
        await until(lambda: self.sink.state is State.OPEN)

    def speak(self, who: str = DG, speech_ms: int = 600, silence_ms: int = 800) -> None:
        self.feed(who, utterance(speech_ms, silence_ms))

    def feed(self, who: str, pcm: bytes) -> None:
        for frame in split_frames(pcm, 16000, 20):
            self.room.deliver_audio(who, frame, 16000)

    def talk_over(self, who: str = DG) -> None:
        self.feed(who, tone(400))

    def interrupt(self, who: str = DG) -> None:
        self.room.deliver_data(who, TOPIC_INTERRUPT, {})

    async def turn_done(self) -> None:
        await until(lambda: self.sink.state is State.OPEN)

    def statuses(self) -> list[dict]:
        return self.room.messages("afi.voice.status")

    def states(self) -> list[str]:
        return [m["state"] for m in self.statuses()]

    def final(self) -> dict:
        return json.loads(self.room.delivered[-1][1])


def start(room: FakeHandsFreeRoom, responder, *, config: voice.HandsFreeConfig | None = None) -> Rig:
    task = asyncio.ensure_future(voice.run_hands_free_room(
        room, config=config or voice.HandsFreeConfig(), responder=responder))
    return Rig(room, task)


async def started(room: FakeHandsFreeRoom, responder, **kw) -> Rig:
    rig = start(room, responder, **kw)
    await until(lambda: room.sink is not None)
    return rig


async def stop(rig: Rig) -> None:
    if rig.sink.state is not State.ENDED:
        rig.room.transport_disconnects()
    await asyncio.wait_for(rig.task, 10)


__all__ = ["async_test", "DG", "OFFICER", "SECOND_DG", "ROOM", "FakeHandsFreeRoom", "Rig", "start", "started", "stop", "until",
           "silence", "tone", "utterance"]
