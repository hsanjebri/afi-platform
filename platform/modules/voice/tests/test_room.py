"""Room loop tests: the sink judges every frame on arrival, a session ends for good, an end closes the port."""
import asyncio
import importlib
import json
import sys
import threading
import time
from contextlib import asynccontextmanager

import pytest

from modules.inference import contract as inference
from modules.voice import contract as voice
from modules.voice import room as room_module
from modules.voice.audio import pcm_to_wav, split_frames
from modules.voice.room import (
    TOPIC_CONSENT,
    TOPIC_REPLY,
    TOPIC_REVOKE,
    TOPIC_STATUS,
    TOPIC_TRANSCRIPT,
    RoomSession,
    State,
    run_room,
)
from modules.voice.settings import VoiceSettings
from modules.voice.tests.audio_gen import tone, utterance
from modules.voice.tests.fake_room import FRAME, FakeRoom
from modules.voice.tests.fakes import (
    REPLY_TEXT,
    TRANSCRIPT_TEXT,
    BlockingResponder,
    DelayGate,
    FixedResponder,
    actions,
    delayed_audit,
    patch_detect,
    patch_inference,
)

ALICE = "alice-identity"
BOB = "bob-identity"
CONSENT = {"consent": True, "notice_version": "v1"}


@pytest.fixture(autouse=True)
def _speech(monkeypatch):
    patch_detect(monkeypatch)
    return patch_inference(monkeypatch)


async def until(pred, timeout: float = 5.0) -> None:
    """Wait for a condition on the loop, polling every 10 ms; never asserts a duration."""
    end = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not reached within the bound")
        await asyncio.sleep(0.01)


class Rig:
    def __init__(self, room: FakeRoom, task: asyncio.Task, sink: RoomSession) -> None:
        self.room, self.task, self.sink = room, task, sink
        self.gates: list[threading.Event] = []

    def gate(self) -> DelayGate:
        gate = DelayGate()
        self.gates.append(gate)
        return gate

    def release_all(self) -> None:
        for gate in self.gates:
            gate.set()
        for gate in self.room._gates.values():
            gate.set()

    async def consent(self, who: str = ALICE, payload: dict | None = None) -> None:
        self.room.deliver_data(who, TOPIC_CONSENT, payload or CONSENT)
        await until(lambda: self.sink.state is State.OPEN)

    def speak(self, who: str = ALICE, rate: int = 16000) -> None:
        for frame in split_frames(utterance(sample_rate=rate), rate, 20):
            self.room.deliver_audio(who, frame, rate)

    async def turn_done(self) -> None:
        await until(lambda: self.sink.state is State.OPEN)

    def revoke(self, who: str = ALICE) -> None:
        self.room.deliver_data(who, TOPIC_REVOKE, {})

    async def finish(self) -> None:
        """run_room returned: no pending task is left (the run_room task itself is done)."""
        await asyncio.wait_for(self.task, 15)
        others = {t for t in asyncio.all_tasks() if t is not asyncio.current_task()}
        assert others == set()

    @property
    def session_id(self) -> str:
        return self.sink.session.config.session_id


@asynccontextmanager
async def started(responder=None, room: FakeRoom | None = None, **overrides):
    room = room or FakeRoom()
    settings = VoiceSettings(_env_file=None, **{"responder_timeout_s": 10, **overrides})
    task = asyncio.create_task(run_room(room, responder=responder or FixedResponder(), settings=settings))
    await until(lambda: room.sink is not None)
    rig = Rig(room, task, room.sink)  # type: ignore[arg-type]
    try:
        yield rig
    finally:
        rig.release_all()
        room.transport_disconnects()
        await asyncio.wait_for(task, 15)


def run(scenario) -> None:
    asyncio.run(scenario())


class TranscribeGate:
    """Suspends inference.transcribe (in the engine's worker thread) until released."""

    def __init__(self, monkeypatch, rig: Rig, room: FakeRoom | None = None) -> None:
        self.gate = rig.gate()
        real = inference.transcribe

        def blocked(request):
            if room is not None:
                room.events.append(("transcribe",))
            self.gate.entered.set()
            self.gate.wait(10)
            return real(request)

        monkeypatch.setattr(inference, "transcribe", blocked)

    async def entered(self) -> None:
        await until(self.gate.entered.is_set)


# ---- G1: judged on arrival ----

def test_frames_before_consent_are_discarded(_speech):
    async def scenario():
        async with started() as rig:
            rig.speak()
            rig.speak(BOB)
            assert rig.sink.state is State.AWAITING
            assert rig.sink.discarded_frames > 0
            assert _speech.transcribe_requests == []
    run(scenario)


def test_frames_during_consent_recording_never_reach_transcription(monkeypatch, _speech):
    async def scenario():
        async with started() as rig:
            gate = delayed_audit(monkeypatch)
            rig.gates.append(gate)
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            await until(gate.entered.is_set)
            assert rig.sink.state is State.RECORDING
            before = rig.sink.discarded_frames
            rig.speak()
            assert rig.sink.discarded_frames > before and rig.sink.state is State.RECORDING
            gate.set()
            await until(lambda: rig.sink.state is State.OPEN)
            assert _speech.transcribe_requests == []  # nothing was kept for later
            rig.speak()  # one utterance now: exactly one transcription
            await until(lambda: len(_speech.transcribe_requests) == 1)
            await rig.turn_done()
            assert len(_speech.transcribe_requests) == 1
    run(scenario)


def test_frames_during_turn_never_become_an_utterance(monkeypatch, _speech):
    async def scenario():
        async with started() as rig:
            await rig.consent()
            gate = TranscribeGate(monkeypatch, rig)
            rig.speak()
            assert rig.sink.state is State.TURN
            await gate.entered()
            before = rig.sink.discarded_frames
            rig.speak()
            rig.speak()
            assert rig.sink.discarded_frames > before and rig.sink.state is State.TURN
            gate.gate.set()
            await rig.turn_done()
            assert len(_speech.transcribe_requests) == 1
            rig.speak()  # the gate is open again: a new utterance is a new turn
            await until(lambda: len(_speech.transcribe_requests) == 2)
            await rig.turn_done()
    run(scenario)


def test_second_consent_while_recording_is_ignored(monkeypatch):
    calls = []
    real = voice.record_consent

    def counting(session, consent):
        calls.append(consent)
        return real(session, consent)

    monkeypatch.setattr(voice, "record_consent", counting)

    async def scenario():
        async with started() as rig:
            gate = delayed_audit(monkeypatch)
            rig.gates.append(gate)
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            await until(gate.entered.is_set)
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            assert rig.sink.state is State.RECORDING
            gate.set()
            await until(lambda: rig.sink.state is State.OPEN)
            assert len(calls) == 1
            assert actions(rig.session_id) == ["voice.consent_granted"]
    run(scenario)


@pytest.mark.parametrize("case", ["grant_completes_after_end", "grant_succeeded_then_revoked",
                                  "turn_released_after_revocation", "revocation_audit_completes"])
def test_no_completion_moves_session_out_of_ended(monkeypatch, case):
    async def scenario():
        async with started() as rig:
            if case == "grant_completes_after_end":
                gate = delayed_audit(monkeypatch)
                rig.gates.append(gate)
                rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
                await until(gate.entered.is_set)
                rig.revoke()
                assert rig.sink.state is State.ENDED
                gate.set()
            elif case == "grant_succeeded_then_revoked":
                # the grant write succeeds in its thread; the revocation reaches the loop before the loop sees the
                # completion, so the completion callback runs on a session that has already ended
                loop = asyncio.get_running_loop()
                real = voice.record_consent

                def grant_then_revoke(session, consent):
                    real(session, consent)
                    loop.call_soon_threadsafe(rig.revoke)

                monkeypatch.setattr(voice, "record_consent", grant_then_revoke)
                rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            elif case == "turn_released_after_revocation":
                await rig.consent()
                gate = TranscribeGate(monkeypatch, rig)
                rig.speak()
                await gate.entered()
                rig.revoke()
                gate.gate.set()
            else:
                await rig.consent()
                rig.revoke()
            await until(lambda: not rig.sink._background)  # every completion has run
            assert rig.sink.state is State.ENDED and rig.sink.end_reason == "revoked"  # no later "end" took over
            assert voice.phase(rig.sink.session) == "ended"
            if case.startswith("grant_"):
                assert rig.room.discard_calls == 0  # the gate never opened
            states = [m.get("state") for m in rig.room.messages(TOPIC_STATUS)]
            assert ("consent_recorded" in states) == (case in ("turn_released_after_revocation",
                                                               "revocation_audit_completes"))
            assert states[-1] == "ended" and TOPIC_TRANSCRIPT not in rig.room.topics()
    run(scenario)


def test_frames_in_ended_discarded_while_old_turn_unwinds(monkeypatch, _speech):
    async def scenario():
        async with started() as rig:
            await rig.consent()
            gate = TranscribeGate(monkeypatch, rig)
            rig.speak()
            await gate.entered()
            rig.revoke()
            before = rig.sink.discarded_frames
            rig.speak()
            rig.speak(BOB)
            assert rig.sink.discarded_frames > before and rig.sink.state is State.ENDED
            gate.gate.set()
            await until(lambda: not rig.sink._background)
            assert len(_speech.transcribe_requests) == 1  # only the old turn's call
            assert rig.sink.state is State.ENDED
    run(scenario)


def test_consent_after_end_is_refused(monkeypatch):
    calls = []
    real = voice.record_consent
    monkeypatch.setattr(voice, "record_consent", lambda s, c: (calls.append(c), real(s, c))[1])

    async def scenario():
        async with started() as rig:
            await rig.consent()
            rig.revoke()
            await until(lambda: not rig.sink._background)
            delivered = list(rig.room.delivered)
            attempts = list(rig.room.attempts)
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            await asyncio.sleep(0.05)
            assert len(calls) == 1 and rig.sink.state is State.ENDED
            assert actions(rig.session_id) == ["voice.consent_granted", "voice.consent_revoked"]
            assert rig.room.delivered == delivered and rig.room.attempts == attempts
            statuses = rig.room.messages(TOPIC_STATUS)
            assert statuses[-1]["state"] == "ended" and statuses[-1]["notice"] == "session_ended"
            assert statuses[-1]["text"] == voice.notice_text("session_ended", "ar")
            assert rig.room.delivered[-1][0] == TOPIC_STATUS
    run(scenario)


@pytest.mark.parametrize("stage", ["stt", "responder"])
def test_revocation_during_turn_takes_effect_before_next_output(monkeypatch, stage):
    async def scenario():
        responder = FixedResponder()
        release = threading.Event()
        if stage == "responder":
            responder = BlockingResponder(release)
        async with started(responder=responder) as rig:
            rig.gates.append(release)
            await rig.consent()
            if stage == "stt":
                gate = TranscribeGate(monkeypatch, rig)
                rig.speak()
                await gate.entered()
            else:
                rig.speak()
                await until(responder.started.is_set)
            rig.revoke()
            if stage == "stt":
                gate.gate.set()
            await until(lambda: not rig.sink._background)
            topics = rig.room.topics()
            assert TOPIC_REPLY not in topics and FRAME not in topics
            if stage == "stt":
                assert TOPIC_TRANSCRIPT not in topics and responder.calls == []
            else:
                assert topics.count(TOPIC_TRANSCRIPT) == 1  # the output made before the revocation
            assert topics[-1] == TOPIC_STATUS and rig.room.messages(TOPIC_STATUS)[-1]["state"] == "ended"
    run(scenario)


@pytest.mark.parametrize("where", ["turn", "consent_write"])
@pytest.mark.parametrize("how", ["revoke", "leave"])
def test_control_events_are_not_delayed_by_a_running_turn(monkeypatch, where, how):
    async def scenario():
        async with started() as rig:
            if where == "turn":
                await rig.consent()
                gate = TranscribeGate(monkeypatch, rig)
                rig.speak()
                await gate.entered()
            else:
                audit_gate = delayed_audit(monkeypatch)
                rig.gates.append(audit_gate)
                rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
                await until(audit_gate.entered.is_set)
            # no await from here to the assertions: the sink returned with the effect already in place
            if how == "revoke":
                rig.revoke()
            else:
                rig.room.leave(ALICE)
            assert rig.sink.state is State.ENDED
            assert rig.room.closed
            assert voice.phase(rig.sink.session) == "ended"
            rig.release_all()
            await until(lambda: not rig.sink._background)
            if where == "consent_write":
                assert actions(rig.session_id) == ["voice.consent_granted", "voice.consent_revoked"]
            assert TOPIC_TRANSCRIPT not in rig.room.topics()
    run(scenario)


# ---- G4: transcript first ----

def test_transcript_sent_before_responder_runs():
    seen: list[list[str]] = []
    room = FakeRoom()

    def responder(request):
        seen.append(room.topics())
        return voice.ResponderReply(text=REPLY_TEXT, level="public")

    async def scenario():
        async with started(responder=responder, room=room) as rig:
            await rig.consent()
            room.script(TOPIC_TRANSCRIPT, "wait")
            rig.speak()
            await until(lambda: TOPIC_TRANSCRIPT in room.attempts)
            await asyncio.sleep(0.2)  # the responder has every chance to run, and must not
            assert seen == []
            room.release(TOPIC_TRANSCRIPT)
            await until(lambda: len(seen) == 1)
            assert TOPIC_TRANSCRIPT in seen[0]
            await rig.turn_done()
    run(scenario)


# ---- G6: time bounds, cancelled sends, closed transport ----

def test_timed_out_send_is_cancelled_before_next_turn(monkeypatch, _speech):
    async def scenario():
        room = FakeRoom()
        async with started(room=room, publish_timeout_s=0.2, cancel_grace_s=1) as rig:
            await rig.consent()
            TranscribeGate(monkeypatch, rig, room).gate.set()  # records every transcribe call in room.events
            room.script(TOPIC_TRANSCRIPT, "wait")
            rig.speak()
            await rig.turn_done()
            assert ("cancelled", TOPIC_TRANSCRIPT) in room.events
            assert rig.sink.state is State.OPEN  # a cancelled send is a failed turn, not an end
            rig.speak()
            await until(lambda: len(_speech.transcribe_requests) == 2)
            await rig.turn_done()
            events = room.events
            assert events.index(("cancelled", TOPIC_TRANSCRIPT)) < [
                i for i, e in enumerate(events) if e == ("transcribe",)][1]
            assert TOPIC_TRANSCRIPT in room.topics()  # the second turn delivered its transcript
    run(scenario)


def test_unconfirmed_cancellation_closes_transport_and_nothing_is_delivered(monkeypatch):
    results = []
    real = voice.handle_utterance
    room = FakeRoom()

    def recording(session, clip):
        result = real(session, clip)
        results.append((result, room.closed))  # was the port already closed when the engine reported?
        return result

    monkeypatch.setattr(voice, "handle_utterance", recording)

    async def scenario():
        async with started(room=room, publish_timeout_s=0.2, cancel_grace_s=0.2) as rig:
            await rig.consent()
            room.script(TOPIC_TRANSCRIPT, "swallow")
            rig.speak()
            await asyncio.wait_for(rig.task, 15)  # run_room returns
            assert [(r.outcome, closed) for r, closed in results] == [("session_closed", True)]
            assert ("closed",) in room.events and rig.sink.end_reason == "send_unconfirmed"
            room.release(TOPIC_TRANSCRIPT)  # the stuck send now tries to deliver
            await until(lambda: ("refused_after_close", TOPIC_TRANSCRIPT) in room.events)
            assert [m["state"] for m in room.messages(TOPIC_STATUS)] == ["consent_recorded", "ended"]
            assert room.topics() == [TOPIC_STATUS, TOPIC_STATUS]  # no transcript, reply or frame; farewell last
    run(scenario)


def test_revocation_cancels_pending_delivery_and_closes_transport():
    async def scenario():
        room = FakeRoom()
        async with started(room=room, publish_timeout_s=30) as rig:  # only the revocation can cancel the send
            await rig.consent()
            room.script(TOPIC_REPLY, "wait")
            rig.speak()
            await until(lambda: TOPIC_REPLY in room.attempts)
            rig.revoke()
            assert room.closed
            await until(lambda: ("cancelled", TOPIC_REPLY) in room.events, timeout=1.0)  # by the end, at once
            await until(lambda: not rig.sink._background)
            assert ("closed",) in room.events
            assert TOPIC_REPLY not in room.topics() and FRAME not in room.topics()
            await rig.finish()
    run(scenario)


@pytest.mark.parametrize("reason", ["revoked", "participant_left", "consent_failed", "send_unconfirmed", "fatal"])
def test_every_session_end_closes_the_transport(monkeypatch, reason):
    async def scenario():
        room = FakeRoom()
        async with started(room=room, publish_timeout_s=0.2, cancel_grace_s=0.2) as rig:
            if reason == "consent_failed":
                room.deliver_data(ALICE, TOPIC_CONSENT, {"consent": True, "notice_version": "v0"})
            else:
                await rig.consent()
            if reason == "revoked":
                rig.revoke()
            elif reason == "participant_left":
                room.leave(ALICE)
            elif reason == "send_unconfirmed":
                room.script(TOPIC_TRANSCRIPT, "swallow")
                rig.speak()
            elif reason == "fatal":
                def boom(session, clip):
                    raise RuntimeError("engine broke")
                monkeypatch.setattr(voice, "handle_utterance", boom)
                rig.speak()
            await asyncio.wait_for(rig.task, 15)
            assert rig.sink.end_reason == reason
            assert room.closed and ("closed",) in room.events
            assert room.close_calls >= 1
            assert voice.phase(rig.sink.session) == "ended"
            if reason == "participant_left":
                assert "ended" not in [m["state"] for m in room.messages(TOPIC_STATUS)]  # no farewell
            else:
                assert room.delivered[-1][0] == TOPIC_STATUS
                assert room.messages(TOPIC_STATUS)[-1]["notice"] == "session_ended"
            if reason != "send_unconfirmed":
                await rig.finish()
            room.release(TOPIC_TRANSCRIPT)
    run(scenario)


def test_run_room_returns_when_transport_closes():
    async def scenario():
        room = FakeRoom()
        async with started(room=room) as rig:
            await rig.consent()
            room.transport_disconnects()
            await rig.finish()
            assert rig.sink.end_reason == "participant_left" and room.closed
            assert not [t for t in threading.enumerate() if t.name == "voice-responder"]
    run(scenario)


def test_run_room_leaves_no_task_when_the_port_never_confirms_close(monkeypatch):
    monkeypatch.setattr(room_module, "CLOSE_WAIT_S", 0.1)

    async def scenario():
        room = FakeRoom()
        room.confirm_close = False
        async with started(room=room) as rig:
            await rig.consent()
            rig.revoke()
            await rig.finish()  # returns by itself, with the wait_closed task cancelled
            assert room.closed and rig.sink.end_reason == "revoked"
    run(scenario)


# ---- G5 and the rest of the room rules ----

@pytest.mark.parametrize("product", ["rassed", "dalila", None])
def test_session_product_comes_from_settings_never_the_client(_speech, product):
    async def scenario():
        async with started(product=product) as rig:
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, {**CONSENT, "product": "dalila" if product != "dalila" else "rassed"})
            assert rig.sink.session is None  # strict: an extra field is ignored
            await rig.consent(payload=CONSENT)
            assert rig.sink.session.config.product == product
    run(scenario)


@pytest.mark.parametrize("level", ["internal", None])
def test_client_data_cannot_raise_level(_speech, level):
    async def scenario():
        async with started(data_level=level) as rig:
            attempt = {**CONSENT, "level": "public", "recognition_locale": "fr-FR", "actor": "mallory",
                       "task": "chat.default"}
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, attempt)
            assert rig.sink.state is State.AWAITING and rig.sink.session is None  # strict: ignored
            await rig.consent(payload=CONSENT)
            config = rig.sink.session.config
            assert config.level == level and config.recognition_locale == "ar-TN"
            assert config.actor.startswith("livekit:") and ALICE not in config.actor
            rig.speak()
            await until(lambda: len(_speech.transcribe_requests) == 1)
            request = _speech.transcribe_requests[0]
            assert request.level == level and request.task == "voice.transcribe"
            await rig.turn_done()
    run(scenario)


def test_unknown_and_oversized_data_is_ignored():
    async def scenario():
        async with started() as rig:
            rig.room.deliver_data(ALICE, "afi.voice.other", b"{}")
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, b"not json")
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, json.dumps({**CONSENT, "pad": "x" * 2000}).encode())
            rig.room.deliver_data(ALICE, TOPIC_REVOKE, {"extra": 1})
            assert rig.sink.state is State.AWAITING and rig.sink.session is None
    run(scenario)


def test_second_participant_ignored(_speech):
    async def scenario():
        async with started() as rig:
            rig.room.deliver_data(BOB, TOPIC_CONSENT, CONSENT)  # bob is first: he is the bound participant
            await until(lambda: rig.sink.state is State.OPEN)
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            rig.speak(ALICE)
            rig.revoke(ALICE)
            rig.room.leave(ALICE)
            assert rig.sink.state is State.OPEN and not rig.room.closed
            assert _speech.transcribe_requests == []
            rig.speak(BOB)
            await until(lambda: len(_speech.transcribe_requests) == 1)
            await rig.turn_done()
    run(scenario)


def test_frame_at_other_rate_discarded(_speech):
    async def scenario():
        async with started() as rig:
            await rig.consent()
            before = rig.sink.discarded_frames
            rig.speak(rate=8000)
            assert rig.sink.discarded_frames > before and rig.sink.state is State.OPEN
            assert _speech.transcribe_requests == []
            rig.speak()
            await until(lambda: len(_speech.transcribe_requests) == 1)
            await rig.turn_done()
    run(scenario)


def test_buffered_audio_discarded_when_gate_opens_and_after_turn():
    async def scenario():
        async with started() as rig:
            assert rig.room.discard_calls == 0
            await rig.consent()
            assert rig.room.discard_calls == 1
            rig.speak()
            await until(lambda: rig.room.discard_calls == 2)
            await rig.turn_done()
    run(scenario)


def test_reply_audio_played_frame_by_frame():
    async def scenario():
        async with started() as rig:
            await rig.consent()
            rig.speak()
            await until(lambda: rig.room.topics().count(FRAME) == 2)
            await rig.turn_done()
            speech = pcm_to_wav(tone(40), 16000)
            assert speech  # the fake speech clip is 40 ms: two 20 ms frames of 640 bytes
            assert [len(p) for label, p in rig.room.delivered if label == FRAME] == [640, 640]
            topics = rig.room.topics()
            assert topics.index(TOPIC_TRANSCRIPT) < topics.index(TOPIC_REPLY) < topics.index(FRAME)
            transcript = rig.room.messages(TOPIC_TRANSCRIPT)[0]
            reply = rig.room.messages(TOPIC_REPLY)[0]
            assert transcript["type"] == "transcript" and transcript["text"] == TRANSCRIPT_TEXT
            assert reply["type"] == "reply" and reply["text"] == REPLY_TEXT and reply["spoken"] is True
            assert reply["session_id"] == transcript["session_id"] == rig.session_id
    run(scenario)


def test_livekit_adapter_import_without_sdk(monkeypatch):
    before = {name for name in sys.modules if name == "livekit" or name.startswith("livekit.")}
    for name in ("modules.voice.livekit_adapter", "modules.voice.room"):
        importlib.import_module(name)
    after = {name for name in sys.modules if name == "livekit" or name.startswith("livekit.")}
    assert after == before  # importing never loads the SDK
    monkeypatch.setitem(sys.modules, "livekit", None)
    monkeypatch.setitem(sys.modules, "livekit.agents", None)

    async def scenario():
        with pytest.raises(voice.VoiceError, match=r"\.\[voice\]"):
            await voice.livekit_entrypoint(object())
    run(scenario)


# ---- audit findings: binding by consent, liberal revocation, bounded waits, unstarted cancellation ----

def test_revocation_is_recorded_even_when_close_raises():
    async def scenario():
        room = FakeRoom()
        room.close_error = RuntimeError("transport broke")
        async with started(room=room) as rig:
            await rig.consent()
            rig.revoke()
            assert rig.sink.state is State.ENDED and rig.sink.end_reason == "revoked"
            await until(lambda: not rig.sink._background)
            assert actions(rig.session_id) == ["voice.consent_granted", "voice.consent_revoked"]
    run(scenario)


def test_audio_never_binds_and_the_consenting_participant_is_bound(_speech):
    async def scenario():
        async with started() as rig:
            rig.speak(BOB)  # bob speaks first: his audio is discarded and binds nothing
            assert rig.sink.state is State.AWAITING and rig.sink.session is None
            assert rig.sink.discarded_frames > 0
            await rig.consent(ALICE)  # alice consents: she is bound and the gate opens for her
            assert rig.sink.state is State.OPEN
            before = rig.sink.discarded_frames
            rig.speak(BOB)
            assert rig.sink.discarded_frames > before and _speech.transcribe_requests == []
            rig.speak(ALICE)
            await until(lambda: len(_speech.transcribe_requests) == 1)
            await rig.turn_done()
    run(scenario)


def test_consent_from_a_participant_who_is_not_bound_is_ignored(monkeypatch, _speech):
    calls = []
    real = voice.record_consent

    def counting(session, consent):
        calls.append(consent)
        return real(session, consent)

    monkeypatch.setattr(voice, "record_consent", counting)

    async def scenario():
        async with started() as rig:
            await rig.consent(ALICE)
            rig.room.deliver_data(BOB, TOPIC_CONSENT, CONSENT)
            rig.speak(BOB)
            assert len(calls) == 1 and rig.sink.state is State.OPEN
            assert _speech.transcribe_requests == []
            assert actions(rig.session_id) == ["voice.consent_granted"]
    run(scenario)


@pytest.mark.parametrize("payload", [b"", b"{}", b'{"extra": 1}', b'{"reason": "bye"}', b"not json", b"[1, 2]",
                                     b"\xff\xfe", b"x" * 5000])
def test_any_revoke_message_from_the_bound_participant_revokes(payload):
    async def scenario():
        async with started() as rig:
            await rig.consent()
            rig.room.deliver_data(ALICE, TOPIC_REVOKE, payload)
            assert rig.sink.state is State.ENDED and rig.sink.end_reason == "revoked"
    run(scenario)


def test_revoke_from_a_participant_who_is_not_bound_is_ignored():
    async def scenario():
        async with started() as rig:
            await rig.consent(ALICE)
            rig.room.deliver_data(BOB, TOPIC_REVOKE, b"")
            rig.room.deliver_data(BOB, TOPIC_REVOKE, {})
            assert rig.sink.state is State.OPEN and not rig.room.closed
    run(scenario)


def test_revoke_before_anyone_is_bound_ends_nothing():
    async def scenario():
        async with started() as rig:
            rig.room.deliver_data(ALICE, TOPIC_REVOKE, b"")
            rig.room.deliver_data(ALICE, TOPIC_REVOKE, {})
            assert rig.sink.state is State.AWAITING and rig.sink.session is None and not rig.room.closed
    run(scenario)


def test_consent_write_that_does_not_resolve_ends_the_session_and_a_late_success_cannot_open_it(monkeypatch):
    async def scenario():
        async with started(consent_timeout_s=0.3) as rig:
            gate = delayed_audit(monkeypatch)
            rig.gates.append(gate)
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            await until(gate.entered.is_set)
            await until(lambda: rig.sink.state is State.ENDED, timeout=3.0)
            assert rig.sink.end_reason == "consent_failed" and rig.room.closed
            assert rig.room.discard_calls == 0
            gate.set()  # the write now succeeds, late
            await until(lambda: not rig.sink._background)
            assert rig.sink.state is State.ENDED and rig.sink.end_reason == "consent_failed"
            assert voice.phase(rig.sink.session) == "ended"
            assert rig.room.discard_calls == 0
            states = [m.get("state") for m in rig.room.messages(TOPIC_STATUS)]
            assert states == ["ended"]
    run(scenario)


def test_a_hung_consent_write_cannot_keep_run_room_from_returning(monkeypatch):
    monkeypatch.setattr(room_module, "DRAIN_TIMEOUT_S", 0.5)

    async def scenario():
        room = FakeRoom()
        async with started(room=room, consent_timeout_s=0.3, cancel_grace_s=0.3) as rig:
            gate = delayed_audit(monkeypatch)
            rig.gates.append(gate)
            room.deliver_data(ALICE, TOPIC_CONSENT, CONSENT)
            await until(gate.entered.is_set)
            await asyncio.wait_for(rig.task, 5)  # the write is still hung: the room returns anyway
            assert not gate.is_set()
    run(scenario)


class _CancelSendsAtBirth:
    """A loop proxy: a delivery task is cancelled the moment it is created, before its first step."""

    def __init__(self, loop) -> None:
        self._loop = loop

    def create_task(self, coro, **kwargs):
        task = self._loop.create_task(coro, **kwargs)
        if "runner" in coro.__qualname__:
            task.cancel()
        return task

    def __getattr__(self, name):
        return getattr(self._loop, name)


def test_cancelled_send_that_never_started_is_not_an_unconfirmed_cancellation(monkeypatch):
    results = []
    real = voice.handle_utterance
    room = FakeRoom()

    def recording(session, clip):
        result = real(session, clip)
        results.append(result.outcome)
        return result

    monkeypatch.setattr(voice, "handle_utterance", recording)

    async def scenario():
        loop = asyncio.get_running_loop()
        async with started(room=room, publish_timeout_s=0.1, cancel_grace_s=1.0) as rig:
            await rig.consent()
            monkeypatch.setattr(rig.sink, "_loop", _CancelSendsAtBirth(loop))
            real_transcribe = inference.transcribe

            def stall_then_transcribe(request):
                # the loop is busy when the transcript send arrives, so the send times out before it starts;
                # then it is cancelled before its first step
                loop.call_soon_threadsafe(time.sleep, 0.4)
                return real_transcribe(request)

            monkeypatch.setattr(inference, "transcribe", stall_then_transcribe)
            rig.speak()
            await rig.turn_done()
            assert results == ["publish_failed"]
            assert rig.sink.state is State.OPEN and not room.closed and rig.sink.end_reason is None
            assert TOPIC_TRANSCRIPT not in room.topics()
    run(scenario)


def test_consent_with_consent_false_records_nothing(monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "record_consent", lambda session, consent: calls.append(consent))

    async def scenario():
        async with started() as rig:
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, {"consent": False, "notice_version": "v1"})
            assert rig.sink.state is State.AWAITING and rig.sink.session is None and calls == []
    run(scenario)


def test_odd_length_frame_while_open_is_discarded_and_the_session_stays_open(_speech):
    async def scenario():
        async with started() as rig:
            await rig.consent()
            before = rig.sink.discarded_frames
            rig.room.deliver_audio(ALICE, tone(20)[:-1], 16000)
            assert rig.sink.discarded_frames == before + 1
            assert rig.sink.state is State.OPEN and not rig.room.closed
            assert _speech.transcribe_requests == []
    run(scenario)


def test_well_formed_consent_over_the_size_limit_is_ignored(monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "record_consent", lambda session, consent: calls.append(consent))
    payload = json.dumps(CONSENT).encode() + b" " * 1100  # valid JSON and a valid payload, only too large
    assert len(payload) > room_module.MAX_PAYLOAD_BYTES

    async def scenario():
        async with started() as rig:
            rig.room.deliver_data(ALICE, TOPIC_CONSENT, payload)
            assert rig.sink.state is State.AWAITING and rig.sink.session is None and calls == []
    run(scenario)


def test_room_segmenter_honours_the_utterance_cap(_speech):
    async def scenario():
        async with started(max_utterance_s=1) as rig:
            await rig.consent()
            for frame in split_frames(tone(1500), 16000, 20):  # continuous tone, no silence at all
                rig.room.deliver_audio(ALICE, frame, 16000)
            await until(lambda: len(_speech.transcribe_requests) == 1)
            wav = _speech.transcribe_requests[0].audio
            assert len(wav) == 44 + 16000 * 2  # exactly the 1 s cap
            await rig.turn_done()
    run(scenario)
